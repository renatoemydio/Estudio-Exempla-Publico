
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
)

const version = "0.50"

type Request struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      json.RawMessage `json:"id,omitempty"`
	Method  string          `json:"method"`
	Params  json.RawMessage `json:"params,omitempty"`
}
type Response struct {
	JSONRPC string      `json:"jsonrpc"`
	ID      interface{} `json:"id"`
	Result  interface{} `json:"result,omitempty"`
	Error   interface{} `json:"error,omitempty"`
}
type ToolCallParams struct {
	Name      string                 `json:"name"`
	Arguments map[string]interface{} `json:"arguments"`
}

type ProcConfig struct {
	SchemaVersion string `json:"schema_version"`
	WhisperCLI    string `json:"whisper_cli"`
	WhisperModel  string `json:"whisper_model"`
	FFmpeg        string `json:"ffmpeg"`
	Language      string `json:"language"`
	Threads       int    `json:"threads"`
}
type WorkersConfig struct {
	SchemaVersion string `json:"schema_version"`
	ModoGPU string `json:"modo_gpu"`
	Operacional struct {
		Backend string `json:"backend"`
		URL string `json:"url"`
		Model string `json:"modelo"`
	} `json:"operacional"`
	Visual struct {
		Backend string `json:"backend"`
		URL string `json:"url"`
	} `json:"visual"`
	Audio struct {
		Backend string `json:"backend"`
		URL string `json:"url"`
		Model string `json:"modelo"`
		LanguageID string `json:"language_id"`
		Voice string `json:"voice"`
		Format string `json:"formato"`
	} `json:"audio"`
}

var programDir, dataDir, procConfigPath, workersConfigPath, wrapperLogPath string

func now() string { return time.Now().Format(time.RFC3339) }
func chooseDataDir() string {
	if v:=strings.TrimSpace(os.Getenv("ESTUDIO_EXEMPLA_DATA_DIR")); v!="" { return filepath.Clean(v) }
	for i,a:=range os.Args {
		if a=="--data-dir" && i+1<len(os.Args) { return filepath.Clean(os.Args[i+1]) }
	}
	if base, err := os.UserConfigDir(); err == nil {
		return filepath.Join(base, "EstudioExempla", "Dados")
	}
	return filepath.Join(programDir, "Dados")
}
func initPaths() error {
	exe,_:=os.Executable()
	programDir=filepath.Dir(exe)
	dataDir=chooseDataDir()
	if err:=os.MkdirAll(dataDir,0755);err!=nil{return err}
	procConfigPath=filepath.Join(dataDir,"processamento_config.json")
	workersConfigPath=filepath.Join(dataDir,"workers_config.json")
	wrapperLogPath=filepath.Join(dataDir,"estudio_v050.log")
	if err:=ensureProcConfig();err!=nil{return err}
	_ = migrateWorkerConfig()
	return nil
}
func logLine(s string) {
	f,err:=os.OpenFile(wrapperLogPath,os.O_CREATE|os.O_APPEND|os.O_WRONLY,0644)
	if err!=nil{return}
	defer f.Close()
	fmt.Fprintf(f,"%s %s\n",now(),s)
}
func defaultProcConfig() ProcConfig {
	return ProcConfig{
		SchemaVersion:"1",
		WhisperCLI:`C:\IA\WhisperCPP\Release\whisper-cli.exe`,
		WhisperModel:`C:\IA\WhisperCPP\ggml-small.bin`,
		FFmpeg:"ffmpeg",
		Language:"pt",
		Threads:8,
	}
}
func ensureProcConfig() error {
	if _,err:=os.Stat(procConfigPath);err==nil{return nil}
	cfg:=defaultProcConfig()
	b,_:=json.MarshalIndent(cfg,"","  ")
	return os.WriteFile(procConfigPath,b,0644)
}
func loadProcConfig() ProcConfig {
	cfg:=defaultProcConfig()
	if b,err:=os.ReadFile(procConfigPath);err==nil{_ = json.Unmarshal(b,&cfg)}
	return cfg
}
func saveProcConfig(cfg ProcConfig) error {
	cfg.SchemaVersion="1"
	b,_:=json.MarshalIndent(cfg,"","  ")
	return os.WriteFile(procConfigPath,b,0644)
}
func migrateWorkerConfig() error {
	b,err:=os.ReadFile(workersConfigPath)
	if err!=nil{return nil}
	var cfg WorkersConfig
	if err:=json.Unmarshal(b,&cfg);err!=nil{return nil}
	changed:=false
	if strings.TrimRight(cfg.Audio.URL,"/")=="http://127.0.0.1:8000" {
		cfg.Audio.URL="http://127.0.0.1:8001"
		changed=true
	}
	if cfg.Audio.LanguageID=="" { cfg.Audio.LanguageID="pt"; changed=true }
	if cfg.Audio.Format=="" { cfg.Audio.Format="mp3"; changed=true }
	if changed {
		out,_:=json.MarshalIndent(cfg,"","  ")
		if err:=os.WriteFile(workersConfigPath,out,0644);err!=nil{return err}
		logLine("workers_config migrado: audio_url=8001")
	}
	return nil
}

type CoreProxy struct {
	cmd *exec.Cmd
	in io.WriteCloser
	out *bufio.Reader
	counter int
	mu sync.Mutex
	started bool
}
var core CoreProxy

func startCore(initParams json.RawMessage) error {
	core.mu.Lock()
	defer core.mu.Unlock()
	if core.started{return nil}
	corePath:=filepath.Join(programDir,"Estudio_Exempla_Core_v0.40.exe")
	if _,err:=os.Stat(corePath);err!=nil{return fmt.Errorf("núcleo v0.40 não encontrado: %v",err)}
	cmd:=exec.Command(corePath,"--data-dir",dataDir)
	in,err:=cmd.StdinPipe();if err!=nil{return err}
	outPipe,err:=cmd.StdoutPipe();if err!=nil{return err}
	errFile,_:=os.OpenFile(wrapperLogPath,os.O_CREATE|os.O_APPEND|os.O_WRONLY,0644)
	if errFile!=nil{cmd.Stderr=errFile}
	if err:=cmd.Start();err!=nil{return err}
	core.cmd=cmd;core.in=in;core.out=bufio.NewReader(outPipe);core.started=true;core.counter=5000
	params:=initParams
	if len(params)==0{
		params=json.RawMessage(`{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"estudio-v050","version":"0.50"}}`)
	}
	if _,err:=coreRoundTripLocked("initialize",params);err!=nil{return err}
	_,_ = fmt.Fprintln(core.in,`{"jsonrpc":"2.0","method":"notifications/initialized"}`)
	return nil
}
func coreRoundTripLocked(method string,params interface{})(map[string]interface{},error){
	core.counter++
	req:=map[string]interface{}{"jsonrpc":"2.0","id":core.counter,"method":method,"params":params}
	b,_:=json.Marshal(req)
	if _,err:=core.in.Write(append(b,'\n'));err!=nil{return nil,err}
	line,err:=core.out.ReadString('\n');if err!=nil{return nil,err}
	var resp map[string]interface{}
	if err:=json.Unmarshal([]byte(strings.TrimSpace(line)),&resp);err!=nil{return nil,err}
	if e,ok:=resp["error"];ok&&e!=nil{return nil,fmt.Errorf("erro do núcleo: %v",e)}
	r,_:=resp["result"].(map[string]interface{})
	return r,nil
}
func coreRoundTrip(method string,params interface{})(map[string]interface{},error){
	if err:=startCore(nil);err!=nil{return nil,err}
	core.mu.Lock();defer core.mu.Unlock()
	return coreRoundTripLocked(method,params)
}

func fileExists(path string) bool {
	info,err:=os.Stat(path)
	return err==nil && !info.IsDir()
}
func resolveFFmpeg(cfg ProcConfig)(string,bool){
	if filepath.IsAbs(cfg.FFmpeg){
		return cfg.FFmpeg,fileExists(cfg.FFmpeg)
	}
	p,err:=exec.LookPath(cfg.FFmpeg)
	if err!=nil{return cfg.FFmpeg,false}
	return p,true
}
func tcpOpen(rawURL string) bool {
	s:=strings.TrimSpace(rawURL)
	s=strings.TrimPrefix(s,"http://")
	s=strings.TrimPrefix(s,"https://")
	if i:=strings.Index(s,"/");i>=0{s=s[:i]}
	if !strings.Contains(s,":"){return false}
	c,err:=net.DialTimeout("tcp",s,1200*time.Millisecond)
	if err!=nil{return false}
	_ = c.Close()
	return true
}
func comfyProbe(url string) bool {
	client:=&http.Client{Timeout:1500*time.Millisecond}
	resp,err:=client.Get(strings.TrimRight(url,"/")+"/system_stats")
	if err!=nil{return false}
	defer resp.Body.Close()
	return resp.StatusCode>=200 && resp.StatusCode<500
}
func loadWorkersConfig() (WorkersConfig,error) {
	var cfg WorkersConfig
	b,err:=os.ReadFile(workersConfigPath)
	if err!=nil{return cfg,err}
	err=json.Unmarshal(b,&cfg)
	return cfg,err
}
func saveWorkersConfig(cfg WorkersConfig) error {
	b,_:=json.MarshalIndent(cfg,"","  ")
	return os.WriteFile(workersConfigPath,b,0644)
}
func autoDetectComfy() (string,bool) {
	cfg,err:=loadWorkersConfig()
	if err==nil && comfyProbe(cfg.Visual.URL){return cfg.Visual.URL,true}
	for p:=8188;p<=8198;p++{
		u:=fmt.Sprintf("http://127.0.0.1:%d",p)
		if comfyProbe(u){
			if err==nil{
				cfg.Visual.URL=u
				_ = saveWorkersConfig(cfg)
			}
			return u,true
		}
	}
	if err==nil{return cfg.Visual.URL,false}
	return "http://127.0.0.1:8188",false
}
func stackStatus() map[string]interface{} {
	pcfg:=loadProcConfig()
	ffp,ffok:=resolveFFmpeg(pcfg)
	wcfg,_:=loadWorkersConfig()
	comfyURL,comfyOK:=autoDetectComfy()
	return map[string]interface{}{
		"aplicacao":"Estúdio Exempla",
		"versao_integracao":version,
		"diretorio_programa":programDir,
		"diretorio_dados":dataDir,
		"ollama":map[string]interface{}{
			"url":wcfg.Operacional.URL,
			"modelo":wcfg.Operacional.Model,
			"porta_respondendo":tcpOpen(wcfg.Operacional.URL),
		},
		"comfyui":map[string]interface{}{
			"url":comfyURL,
			"api_detectada":comfyOK,
		},
		"chatterbox":map[string]interface{}{
			"url":wcfg.Audio.URL,
			"porta_respondendo":tcpOpen(wcfg.Audio.URL),
			"modelos_ml":`C:\IA\ChatterboxTtsDesktop-V0120\ModelsMl`,
		},
		"whisper_cpp":map[string]interface{}{
			"cli":pcfg.WhisperCLI,
			"cli_existe":fileExists(pcfg.WhisperCLI),
			"modelo":pcfg.WhisperModel,
			"modelo_existe":fileExists(pcfg.WhisperModel),
			"idioma":pcfg.Language,
		},
		"ffmpeg":map[string]interface{}{
			"executavel":ffp,
			"disponivel":ffok,
		},
		"configuracao_processamento":procConfigPath,
	}
}
func configureProcessing(args map[string]interface{})(ProcConfig,error){
	cfg:=loadProcConfig()
	if v,ok:=args["whisper_cli"].(string);ok&&v!=""{cfg.WhisperCLI=v}
	if v,ok:=args["whisper_model"].(string);ok&&v!=""{cfg.WhisperModel=v}
	if v,ok:=args["ffmpeg"].(string);ok&&v!=""{cfg.FFmpeg=v}
	if v,ok:=args["idioma"].(string);ok&&v!=""{cfg.Language=v}
	if v,ok:=args["threads"].(float64);ok&&v>0{cfg.Threads=int(v)}
	return cfg,saveProcConfig(cfg)
}
func parseCoreTextResult(r map[string]interface{})(string,error){
	content,ok:=r["content"].([]interface{})
	if !ok||len(content)==0{return "",fmt.Errorf("resposta inválida do núcleo")}
	item,_:=content[0].(map[string]interface{})
	txt,_:=item["text"].(string)
	return txt,nil
}
func coreRoot() (string,error){
	r,err:=coreRoundTrip("tools/call",map[string]interface{}{"name":"exempla_configuracao","arguments":map[string]interface{}{}})
	if err!=nil{return "",err}
	txt,err:=parseCoreTextResult(r);if err!=nil{return "",err}
	var m map[string]interface{}
	if err:=json.Unmarshal([]byte(txt),&m);err!=nil{return "",err}
	root,_:=m["raiz_exempla"].(string)
	if root==""{return "",fmt.Errorf("raiz do Exempla não configurada")}
	return filepath.Clean(root),nil
}
func safeRelative(rel string)(string,error){
	root,err:=coreRoot();if err!=nil{return "",err}
	if filepath.IsAbs(rel){return "",fmt.Errorf("use caminho relativo à raiz do Exempla")}
	clean:=filepath.Clean(rel)
	if clean==".."||strings.HasPrefix(clean,".."+string(os.PathSeparator)){return "",fmt.Errorf("caminho fora da raiz não permitido")}
	full:=filepath.Join(root,clean)
	r2,err:=filepath.Rel(root,full);if err!=nil{return "",err}
	if r2==".."||strings.HasPrefix(r2,".."+string(os.PathSeparator)){return "",fmt.Errorf("caminho fora da raiz não permitido")}
	return full,nil
}
func runWhisper(args map[string]interface{})(map[string]interface{},error){
	audioRel,_:=args["audio_relativo"].(string)
	outRel,_:=args["saida_base_relativa"].(string)
	if audioRel==""{return nil,fmt.Errorf("audio_relativo obrigatório")}
	if outRel==""{outRel=audioRel+"_whisper"}
	audioFull,err:=safeRelative(audioRel);if err!=nil{return nil,err}
	outFull,err:=safeRelative(outRel);if err!=nil{return nil,err}
	if err:=os.MkdirAll(filepath.Dir(outFull),0755);err!=nil{return nil,err}
	cfg:=loadProcConfig()
	if !fileExists(cfg.WhisperCLI){return nil,fmt.Errorf("whisper-cli.exe não encontrado em %s",cfg.WhisperCLI)}
	if !fileExists(cfg.WhisperModel){return nil,fmt.Errorf("modelo Whisper não encontrado em %s",cfg.WhisperModel)}

	ffmpegPath,ok:=resolveFFmpeg(cfg);if !ok{return nil,fmt.Errorf("FFmpeg não encontrado")}
	tmpWav:=outFull+"_16k.wav"
	cmd:=exec.Command(ffmpegPath,"-y","-i",audioFull,"-ac","1","-ar","16000",tmpWav)
	if out,err:=cmd.CombinedOutput();err!=nil{return nil,fmt.Errorf("FFmpeg falhou: %s",string(out))}
	defer os.Remove(tmpWav)

	wa:=[]string{"-m",cfg.WhisperModel,"-f",tmpWav,"-l",cfg.Language,"-t",strconv.Itoa(cfg.Threads),"-ml","1","-ojf","-of",outFull}
	wcmd:=exec.Command(cfg.WhisperCLI,wa...)
	out,err:=wcmd.CombinedOutput()
	if err!=nil{return nil,fmt.Errorf("whisper.cpp falhou: %s",string(out))}
	jsonPath:=outFull+".json"
	if !fileExists(jsonPath){return nil,fmt.Errorf("whisper.cpp terminou sem criar %s",jsonPath)}
	return map[string]interface{}{
		"ok":true,
		"audio_relativo":audioRel,
		"json_relativo":outRel+".json",
		"idioma":cfg.Language,
		"modelo":cfg.WhisperModel,
	},nil
}

func toolDefs() []interface{} {
	empty:=map[string]interface{}{"type":"object","properties":map[string]interface{}{},"additionalProperties":false}
	return []interface{}{
		map[string]interface{}{"name":"exempla_stack_status","description":"Resume toda a pilha local do Exempla: Ollama, ComfyUI, Chatterbox, whisper.cpp e FFmpeg.","inputSchema":empty},
		map[string]interface{}{"name":"exempla_processamento_configuracao","description":"Consulta caminhos do whisper.cpp e FFmpeg.","inputSchema":empty},
		map[string]interface{}{"name":"exempla_processamento_configurar","description":"Configura caminhos locais de whisper.cpp/FFmpeg sem recompilar.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"whisper_cli":map[string]interface{}{"type":"string"},
			"whisper_model":map[string]interface{}{"type":"string"},
			"ffmpeg":map[string]interface{}{"type":"string"},
			"idioma":map[string]interface{}{"type":"string"},
			"threads":map[string]interface{}{"type":"integer"},
		}}},
		map[string]interface{}{"name":"exempla_alinhar_audio","description":"Converte o áudio com FFmpeg e executa whisper.cpp com timestamps por palavra, gerando JSON dentro da árvore do Exempla.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"audio_relativo":map[string]interface{}{"type":"string"},
			"saida_base_relativa":map[string]interface{}{"type":"string"},
		},"required":[]string{"audio_relativo"}}},
	}
}
func isV050Tool(n string) bool {
	return n=="exempla_stack_status"||n=="exempla_processamento_configuracao"||n=="exempla_processamento_configurar"||n=="exempla_alinhar_audio"
}
func textResult(v interface{},isErr bool) map[string]interface{} {
	b,_:=json.MarshalIndent(v,"","  ")
	return map[string]interface{}{"content":[]interface{}{map[string]interface{}{"type":"text","text":string(b)}},"isError":isErr}
}
func handleV050(p ToolCallParams)(interface{},error){
	switch p.Name{
	case "exempla_stack_status":
		return textResult(stackStatus(),false),nil
	case "exempla_processamento_configuracao":
		return textResult(loadProcConfig(),false),nil
	case "exempla_processamento_configurar":
		cfg,err:=configureProcessing(p.Arguments);if err!=nil{return nil,err}
		return textResult(cfg,false),nil
	case "exempla_alinhar_audio":
		v,err:=runWhisper(p.Arguments);if err!=nil{return nil,err}
		return textResult(v,false),nil
	}
	return nil,fmt.Errorf("ferramenta v0.50 desconhecida")
}
func idValue(raw json.RawMessage)interface{}{var v interface{};_ = json.Unmarshal(raw,&v);return v}

func dispatch(req Request)(interface{},interface{}){
	switch req.Method{
	case "initialize":
		if err:=startCore(req.Params);err!=nil{return nil,map[string]interface{}{"code":-32603,"message":err.Error()}}
		var p map[string]interface{};_ = json.Unmarshal(req.Params,&p)
		proto:="2025-06-18";if x,ok:=p["protocolVersion"].(string);ok&&x!=""{proto=x}
		return map[string]interface{}{
			"protocolVersion":proto,
			"capabilities":map[string]interface{}{"tools":map[string]interface{}{"listChanged":false}},
			"serverInfo":map[string]interface{}{"name":"estudio_exempla","title":"Estúdio Exempla","version":version},
			"instructions":"Estúdio Exempla v0.50: núcleo + workers + processamento local de áudio/legendas.",
		},nil
	case "ping":return map[string]interface{}{},nil
	case "tools/list":
		r,err:=coreRoundTrip("tools/list",map[string]interface{}{});if err!=nil{return nil,map[string]interface{}{"code":-32603,"message":err.Error()}}
		ts,_:=r["tools"].([]interface{})
		ts=append(ts,toolDefs()...)
		return map[string]interface{}{"tools":ts},nil
	case "tools/call":
		var p ToolCallParams
		if err:=json.Unmarshal(req.Params,&p);err!=nil{return nil,map[string]interface{}{"code":-32602,"message":"Invalid params"}}
		if isV050Tool(p.Name){
			v,err:=handleV050(p)
			if err!=nil{return textResult(map[string]string{"erro":err.Error()},true),nil}
			return v,nil
		}
		r,err:=coreRoundTrip("tools/call",map[string]interface{}{"name":p.Name,"arguments":p.Arguments})
		if err!=nil{return nil,map[string]interface{}{"code":-32603,"message":err.Error()}}
		return r,nil
	}
	return nil,map[string]interface{}{"code":-32601,"message":"Method not found"}
}
func serve(rd io.Reader,wr io.Writer){
	sc:=bufio.NewScanner(rd);sc.Buffer(make([]byte,4096),4*1024*1024)
	enc:=json.NewEncoder(wr);enc.SetEscapeHTML(false)
	for sc.Scan(){
		line:=strings.TrimSpace(sc.Text());if line==""{continue}
		var req Request
		if err:=json.Unmarshal([]byte(line),&req);err!=nil{continue}
		if len(req.ID)==0{
			if req.Method=="notifications/initialized"&&core.started{
				core.mu.Lock();_,_ = fmt.Fprintln(core.in,line);core.mu.Unlock()
			}
			continue
		}
		res,rpcErr:=dispatch(req)
		resp:=Response{JSONRPC:"2.0",ID:idValue(req.ID),Result:res,Error:rpcErr}
		if rpcErr!=nil{resp.Result=nil}
		_ = enc.Encode(resp)
	}
}
func selftest(){
	if err:=initPaths();err!=nil{fmt.Println("SELFTEST_FAIL:",err);return}
	initParams:=json.RawMessage(`{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"v050-selftest","version":"0.50"}}`)
	if err:=startCore(initParams);err!=nil{fmt.Println("SELFTEST_FAIL core:",err);return}
	r,err:=coreRoundTrip("tools/list",map[string]interface{}{})
	if err!=nil{fmt.Println("SELFTEST_FAIL tools:",err);return}
	coreTools,_:=r["tools"].([]interface{})
	fmt.Println("SELFTEST_OK")
	fmt.Println("Estudio Exempla v"+version)
	fmt.Println("Ferramentas herdadas:",len(coreTools))
	fmt.Println("Ferramentas v0.50:",len(toolDefs()))
	fmt.Println("Diretorio de dados:",dataDir)
	fmt.Println("Config processamento:",procConfigPath)
}
func main(){
	if err:=initPaths();err!=nil{
		fmt.Fprintln(os.Stderr,"Falha ao inicializar:",err);os.Exit(2)
	}
	if len(os.Args)>1&&os.Args[1]=="--selftest"{selftest();return}
	serve(os.Stdin,os.Stdout)
}
