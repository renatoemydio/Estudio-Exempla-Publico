
package main

import (
	"bufio"
	"bytes"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
)

const version = "0.40"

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

type OperationalConfig struct {
	Backend   string `json:"backend"`
	URL       string `json:"url"`
	Model     string `json:"modelo"`
	KeepAlive string `json:"keep_alive"`
	Timeout   int    `json:"timeout_segundos"`
}
type VisualConfig struct {
	Backend string `json:"backend"`
	URL     string `json:"url"`
	Timeout int    `json:"timeout_segundos"`
}
type AudioConfig struct {
	Backend    string  `json:"backend"`
	URL        string  `json:"url"`
	Model      string  `json:"modelo"`
	LanguageID string  `json:"language_id"`
	Voice      string  `json:"voice"`
	Format     string  `json:"formato"`
	Exaggeration float64 `json:"exaggeration"`
	CFGWeight  float64 `json:"cfg_weight"`
	Timeout    int     `json:"timeout_segundos"`
}
type WorkersConfig struct {
	SchemaVersion string            `json:"schema_version"`
	ModoGPU       string            `json:"modo_gpu"`
	Operacional   OperationalConfig `json:"operacional"`
	Visual        VisualConfig      `json:"visual"`
	Audio         AudioConfig       `json:"audio"`
}
type RuntimeState struct {
	WorkerAtivo string `json:"worker_ativo"`
	JobID       string `json:"job_id,omitempty"`
	Desde       string `json:"desde,omitempty"`
}

var programDir, dataDir, workersConfigPath, workersLogPath string
var runtime RuntimeState
var runtimeMu sync.Mutex
var httpClient = &http.Client{Timeout: 30 * time.Second}

func now() string { return time.Now().Format(time.RFC3339) }

func chooseDataDir() string {
	if v := strings.TrimSpace(os.Getenv("ESTUDIO_EXEMPLA_DATA_DIR")); v != "" {
		return filepath.Clean(v)
	}
	for i, a := range os.Args {
		if a=="--data-dir" && i+1<len(os.Args) { return filepath.Clean(os.Args[i+1]) }
	}
	if base, err := os.UserConfigDir(); err == nil {
		return filepath.Join(base, "EstudioExempla", "Dados")
	}
	return filepath.Join(programDir, "Dados")
}
func initPaths() error {
	exe, _ := os.Executable()
	programDir = filepath.Dir(exe)
	dataDir = chooseDataDir()
	if err := os.MkdirAll(dataDir, 0755); err != nil { return err }
	workersConfigPath = filepath.Join(dataDir, "workers_config.json")
	workersLogPath = filepath.Join(dataDir, "estudio_workers.log")
	return ensureDefaultWorkersConfig()
}
func logWorker(s string) {
	f, err := os.OpenFile(workersLogPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil { return }
	defer f.Close()
	fmt.Fprintf(f, "%s %s\n", now(), s)
}
func defaultWorkersConfig() WorkersConfig {
	return WorkersConfig{
		SchemaVersion:"1",
		ModoGPU:"EXCLUSIVO",
		Operacional:OperationalConfig{
			Backend:"ollama",
			URL:"http://127.0.0.1:11434",
			Model:"qwen3-vl:8b-instruct-q4_K_M",
			KeepAlive:"0s",
			Timeout:300,
		},
		Visual:VisualConfig{
			Backend:"comfyui",
			URL:"http://127.0.0.1:8188",
			Timeout:1800,
		},
		Audio:AudioConfig{
			Backend:"chatterbox-open-tts",
			URL:"http://127.0.0.1:8000",
			Model:"ResembleAI/Chatterbox-Multilingual-pt-br",
			LanguageID:"pt",
			Voice:"default",
			Format:"mp3",
			Exaggeration:0.5,
			CFGWeight:0.5,
			Timeout:1800,
		},
	}
}
func ensureDefaultWorkersConfig() error {
	if _, err := os.Stat(workersConfigPath); err == nil { return nil }
	cfg := defaultWorkersConfig()
	b, _ := json.MarshalIndent(cfg, "", "  ")
	return os.WriteFile(workersConfigPath, b, 0644)
}
func loadWorkersConfig() WorkersConfig {
	cfg := defaultWorkersConfig()
	if b, err := os.ReadFile(workersConfigPath); err == nil {
		_ = json.Unmarshal(b, &cfg)
	}
	return cfg
}
func saveWorkersConfig(cfg WorkersConfig) error {
	cfg.SchemaVersion = "1"
	b, _ := json.MarshalIndent(cfg, "", "  ")
	return os.WriteFile(workersConfigPath, b, 0644)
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
	if core.started { return nil }
	corePath := filepath.Join(programDir, "Estudio_Exempla_Core_v0.30.exe")
	if _, err := os.Stat(corePath); err != nil {
		return fmt.Errorf("núcleo v0.30 não encontrado: %v", err)
	}
	cmd := exec.Command(corePath, "--data-dir", dataDir)
	in, err := cmd.StdinPipe(); if err != nil { return err }
	outPipe, err := cmd.StdoutPipe(); if err != nil { return err }
	errFile, _ := os.OpenFile(workersLogPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if errFile != nil { cmd.Stderr = errFile }
	if err := cmd.Start(); err != nil { return err }

	core.cmd = cmd
	core.in = in
	core.out = bufio.NewReader(outPipe)
	core.started = true
	core.counter = 1000

	params := initParams
	if len(params)==0 {
		params = json.RawMessage(`{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"estudio-v040","version":"0.40"}}`)
	}
	_, err = coreRoundTripLocked("initialize", params)
	if err != nil { return err }
	_, _ = fmt.Fprintln(core.in, `{"jsonrpc":"2.0","method":"notifications/initialized"}`)
	return nil
}
func coreRoundTripLocked(method string, params interface{}) (map[string]interface{}, error) {
	core.counter++
	req := map[string]interface{}{"jsonrpc":"2.0","id":core.counter,"method":method,"params":params}
	b, _ := json.Marshal(req)
	if _, err := core.in.Write(append(b,'\n')); err != nil { return nil,err }
	line, err := core.out.ReadString('\n')
	if err != nil { return nil,err }
	var resp map[string]interface{}
	if err := json.Unmarshal([]byte(strings.TrimSpace(line)), &resp); err != nil { return nil,err }
	if e, ok := resp["error"]; ok && e != nil { return nil,fmt.Errorf("erro do núcleo: %v",e) }
	r, _ := resp["result"].(map[string]interface{})
	return r,nil
}
func coreRoundTrip(method string, params interface{}) (map[string]interface{}, error) {
	if err := startCore(nil); err != nil { return nil,err }
	core.mu.Lock(); defer core.mu.Unlock()
	return coreRoundTripLocked(method, params)
}
func callCoreTool(name string, args map[string]interface{}) (map[string]interface{},error) {
	return coreRoundTrip("tools/call", map[string]interface{}{"name":name,"arguments":args})
}
func coreConfig() (map[string]interface{},error) {
	r,err:=callCoreTool("exempla_configuracao",map[string]interface{}{})
	if err!=nil{return nil,err}
	content,ok:=r["content"].([]interface{});if !ok||len(content)==0{return nil,fmt.Errorf("resposta inválida do núcleo")}
	item,_:=content[0].(map[string]interface{});txt,_:=item["text"].(string)
	var cfg map[string]interface{}
	if err:=json.Unmarshal([]byte(txt),&cfg);err!=nil{return nil,err}
	return cfg,nil
}
func rootPath() (string,error) {
	cfg,err:=coreConfig();if err!=nil{return "",err}
	root,_:=cfg["raiz_exempla"].(string)
	if strings.TrimSpace(root)==""{return "",fmt.Errorf("raiz do Exempla não configurada")}
	return filepath.Clean(root),nil
}
func safeRelativePath(rel string)(string,error) {
	root,err:=rootPath();if err!=nil{return "",err}
	if filepath.IsAbs(rel){return "",fmt.Errorf("use caminho relativo à raiz do Exempla")}
	clean:=filepath.Clean(rel)
	if clean==".."||strings.HasPrefix(clean,".."+string(os.PathSeparator)){return "",fmt.Errorf("caminho fora da raiz não permitido")}
	full:=filepath.Join(root,clean)
	r2,err:=filepath.Rel(root,full);if err!=nil{return "",err}
	if r2==".."||strings.HasPrefix(r2,".."+string(os.PathSeparator)){return "",fmt.Errorf("caminho fora da raiz não permitido")}
	return full,nil
}

func httpJSON(method,url string,body interface{},timeout int)([]byte,int,error){
	var rd io.Reader
	if body!=nil { b,_:=json.Marshal(body);rd=bytes.NewReader(b) }
	req,err:=http.NewRequest(method,url,rd);if err!=nil{return nil,0,err}
	if body!=nil{req.Header.Set("Content-Type","application/json")}
	client:=&http.Client{Timeout:time.Duration(timeout)*time.Second}
	resp,err:=client.Do(req);if err!=nil{return nil,0,err}
	defer resp.Body.Close()
	data,err:=io.ReadAll(resp.Body)
	return data,resp.StatusCode,err
}
func probeURL(url string,timeout int)(bool,int,string){
	client:=&http.Client{Timeout:time.Duration(timeout)*time.Second}
	resp,err:=client.Get(url)
	if err!=nil{return false,0,err.Error()}
	defer resp.Body.Close()
	b,_:=io.ReadAll(io.LimitReader(resp.Body,2048))
	return resp.StatusCode>=200&&resp.StatusCode<500,resp.StatusCode,string(b)
}

func acquireWorker(name,job string) error {
	runtimeMu.Lock();defer runtimeMu.Unlock()
	if runtime.WorkerAtivo!=""&&runtime.WorkerAtivo!=name{
		return fmt.Errorf("GPU reservada pelo worker %s desde %s",runtime.WorkerAtivo,runtime.Desde)
	}
	runtime.WorkerAtivo=name;runtime.JobID=job;runtime.Desde=now()
	return nil
}
func releaseWorker(name string){
	runtimeMu.Lock();defer runtimeMu.Unlock()
	if name==""||runtime.WorkerAtivo==name{runtime=RuntimeState{}}
}
func runtimeSnapshot()RuntimeState{runtimeMu.Lock();defer runtimeMu.Unlock();return runtime}

func operationalStatus(cfg WorkersConfig)map[string]interface{}{
	ok,code,body:=probeURL(strings.TrimRight(cfg.Operacional.URL,"/")+"/api/tags",3)
	out:=map[string]interface{}{"backend":cfg.Operacional.Backend,"url":cfg.Operacional.URL,"modelo":cfg.Operacional.Model,"disponivel":ok,"http_status":code}
	if !ok{out["detalhe"]=body;return out}
	var tags map[string]interface{};_ = json.Unmarshal([]byte(body),&tags)
	found:=false
	if ms,ok:=tags["models"].([]interface{});ok{
		for _,m:=range ms{
			if mm,ok:=m.(map[string]interface{});ok{
				n,_:=mm["name"].(string);model,_:=mm["model"].(string)
				if n==cfg.Operacional.Model||model==cfg.Operacional.Model{found=true}
			}
		}
	}
	out["modelo_instalado"]=found
	return out
}
func visualStatus(cfg WorkersConfig)map[string]interface{}{
	ok,code,body:=probeURL(strings.TrimRight(cfg.Visual.URL,"/")+"/system_stats",3)
	if !ok {
		ok,code,body=probeURL(strings.TrimRight(cfg.Visual.URL,"/")+"/queue",3)
	}
	out:=map[string]interface{}{"backend":cfg.Visual.Backend,"url":cfg.Visual.URL,"disponivel":ok,"http_status":code}
	if !ok{out["detalhe"]=body}
	return out
}
func audioStatus(cfg WorkersConfig)map[string]interface{}{
	ok,code,body:=probeURL(strings.TrimRight(cfg.Audio.URL,"/")+"/healthz",3)
	out:=map[string]interface{}{"backend":cfg.Audio.Backend,"url":cfg.Audio.URL,"modelo":cfg.Audio.Model,"language_id":cfg.Audio.LanguageID,"disponivel":ok,"http_status":code}
	if ok{
		var h interface{}
		if json.Unmarshal([]byte(body),&h)==nil{out["health"]=h}
	}else{out["detalhe"]=body}
	return out
}
func workersStatus()map[string]interface{}{
	cfg:=loadWorkersConfig()
	return map[string]interface{}{
		"versao_worker_layer":version,
		"modo_gpu":cfg.ModoGPU,
		"runtime":runtimeSnapshot(),
		"operacional":operationalStatus(cfg),
		"visual":visualStatus(cfg),
		"audio":audioStatus(cfg),
		"configuracao":workersConfigPath,
	}
}
func configureWorkers(args map[string]interface{})(WorkersConfig,error){
	cfg:=loadWorkersConfig()
	if v,ok:=args["modo_gpu"].(string);ok&&v!=""{cfg.ModoGPU=v}
	if v,ok:=args["operacional_url"].(string);ok&&v!=""{cfg.Operacional.URL=v}
	if v,ok:=args["operacional_modelo"].(string);ok&&v!=""{cfg.Operacional.Model=v}
	if v,ok:=args["visual_url"].(string);ok&&v!=""{cfg.Visual.URL=v}
	if v,ok:=args["audio_url"].(string);ok&&v!=""{cfg.Audio.URL=v}
	if v,ok:=args["audio_modelo"].(string);ok&&v!=""{cfg.Audio.Model=v}
	if v,ok:=args["audio_language_id"].(string);ok&&v!=""{cfg.Audio.LanguageID=v}
	if v,ok:=args["audio_voice"].(string);ok&&v!=""{cfg.Audio.Voice=v}
	if err:=saveWorkersConfig(cfg);err!=nil{return cfg,err}
	return cfg,nil
}

func runOperational(args map[string]interface{})(map[string]interface{},error){
	cfg:=loadWorkersConfig()
	prompt,_:=args["prompt"].(string)
	if strings.TrimSpace(prompt)==""{return nil,fmt.Errorf("prompt obrigatório")}
	if err:=acquireWorker("operacional","");err!=nil{return nil,err}
	defer releaseWorker("operacional")

	msg:=map[string]interface{}{"role":"user","content":prompt}
	if rel,ok:=args["imagem_relativa"].(string);ok&&strings.TrimSpace(rel)!=""{
		full,err:=safeRelativePath(rel);if err!=nil{return nil,err}
		b,err:=os.ReadFile(full);if err!=nil{return nil,err}
		msg["images"]=[]string{base64.StdEncoding.EncodeToString(b)}
	}
	body:=map[string]interface{}{
		"model":cfg.Operacional.Model,
		"messages":[]interface{}{msg},
		"stream":false,
		"keep_alive":cfg.Operacional.KeepAlive,
	}
	data,code,err:=httpJSON("POST",strings.TrimRight(cfg.Operacional.URL,"/")+"/api/chat",body,cfg.Operacional.Timeout)
	if err!=nil{return nil,err}
	if code<200||code>=300{return nil,fmt.Errorf("Ollama HTTP %d: %s",code,string(data))}
	var resp map[string]interface{};if err:=json.Unmarshal(data,&resp);err!=nil{return nil,err}
	content:=""
	if m,ok:=resp["message"].(map[string]interface{});ok{content,_=m["content"].(string)}
	logWorker("OPERACIONAL_OK model="+cfg.Operacional.Model)
	return map[string]interface{}{"modelo":cfg.Operacional.Model,"resposta":content,"resposta_bruta":resp},nil
}

func queueVisual(args map[string]interface{})(map[string]interface{},error){
	cfg:=loadWorkersConfig()
	rel,_:=args["workflow_relativo"].(string)
	if strings.TrimSpace(rel)==""{return nil,fmt.Errorf("workflow_relativo obrigatório")}
	full,err:=safeRelativePath(rel);if err!=nil{return nil,err}
	b,err:=os.ReadFile(full);if err!=nil{return nil,err}
	var wf interface{};if err:=json.Unmarshal(b,&wf);err!=nil{return nil,fmt.Errorf("workflow JSON inválido: %v",err)}
	if err:=acquireWorker("visual","");err!=nil{return nil,err}
	body:=map[string]interface{}{"prompt":wf}
	data,code,err:=httpJSON("POST",strings.TrimRight(cfg.Visual.URL,"/")+"/prompt",body,20)
	if err!=nil{releaseWorker("visual");return nil,err}
	if code<200||code>=300{releaseWorker("visual");return nil,fmt.Errorf("ComfyUI HTTP %d: %s",code,string(data))}
	var resp map[string]interface{};if err:=json.Unmarshal(data,&resp);err!=nil{releaseWorker("visual");return nil,err}
	promptID,_:=resp["prompt_id"].(string)
	runtimeMu.Lock();runtime.JobID=promptID;runtimeMu.Unlock()
	logWorker("VISUAL_QUEUED prompt_id="+promptID)
	return map[string]interface{}{"prompt_id":promptID,"resposta":resp,"gpu_reservada":true},nil
}
func checkVisual(args map[string]interface{})(map[string]interface{},error){
	cfg:=loadWorkersConfig()
	id,_:=args["prompt_id"].(string)
	if strings.TrimSpace(id)==""{
		id=runtimeSnapshot().JobID
	}
	if strings.TrimSpace(id)==""{return nil,fmt.Errorf("prompt_id obrigatório")}
	url:=strings.TrimRight(cfg.Visual.URL,"/")+"/history/"+id
	data,code,err:=httpJSON("GET",url,nil,10);if err!=nil{return nil,err}
	if code<200||code>=300{return nil,fmt.Errorf("ComfyUI HTTP %d: %s",code,string(data))}
	var resp map[string]interface{};if err:=json.Unmarshal(data,&resp);err!=nil{return nil,err}
	_,done:=resp[id]
	if done{releaseWorker("visual")}
	return map[string]interface{}{"prompt_id":id,"concluido":done,"historico":resp,"gpu_liberada":done},nil
}

func generateAudio(args map[string]interface{})(map[string]interface{},error){
	cfg:=loadWorkersConfig()
	text,_:=args["texto"].(string);outRel,_:=args["saida_relativa"].(string)
	if strings.TrimSpace(text)==""||strings.TrimSpace(outRel)==""{return nil,fmt.Errorf("texto e saida_relativa são obrigatórios")}
	full,err:=safeRelativePath(outRel);if err!=nil{return nil,err}
	if err:=os.MkdirAll(filepath.Dir(full),0755);err!=nil{return nil,err}
	if err:=acquireWorker("audio","");err!=nil{return nil,err}
	defer releaseWorker("audio")
	voice:=cfg.Audio.Voice
	if v,ok:=args["voice"].(string);ok&&v!=""{voice=v}
	lang:=cfg.Audio.LanguageID
	if v,ok:=args["language_id"].(string);ok&&v!=""{lang=v}
	format:=strings.TrimPrefix(strings.ToLower(filepath.Ext(full)),".")
	if format==""{format=cfg.Audio.Format}
	body:=map[string]interface{}{
		"model":cfg.Audio.Model,
		"input":text,
		"voice":voice,
		"language_id":lang,
		"response_format":format,
		"exaggeration":cfg.Audio.Exaggeration,
		"cfg_weight":cfg.Audio.CFGWeight,
	}
	data,code,err:=httpJSON("POST",strings.TrimRight(cfg.Audio.URL,"/")+"/v1/audio/speech",body,cfg.Audio.Timeout)
	if err!=nil{return nil,err}
	if code<200||code>=300{return nil,fmt.Errorf("Chatterbox HTTP %d: %s",code,string(data))}
	if err:=os.WriteFile(full,data,0644);err!=nil{return nil,err}
	logWorker("AUDIO_OK file="+outRel)
	return map[string]interface{}{"ok":true,"saida_relativa":outRel,"bytes":len(data),"voice":voice,"language_id":lang,"formato":format},nil
}

func releaseGPU(args map[string]interface{})(map[string]interface{},error){
	force,_:=args["forcar"].(bool)
	r:=runtimeSnapshot()
	if r.WorkerAtivo==""{return map[string]interface{}{"ok":true,"mensagem":"nenhum worker reservava a GPU"},nil}
	if r.WorkerAtivo=="visual"&&!force{
		return map[string]interface{}{"ok":false,"mensagem":"worker visual ativo; verifique o prompt ou use forcar=true"},nil
	}
	if r.WorkerAtivo=="operacional"{
		cfg:=loadWorkersConfig()
		body:=map[string]interface{}{"model":cfg.Operacional.Model,"prompt":"","keep_alive":0}
		_,_,_ = httpJSON("POST",strings.TrimRight(cfg.Operacional.URL,"/")+"/api/generate",body,5)
	}
	releaseWorker("")
	return map[string]interface{}{"ok":true,"worker_liberado":r.WorkerAtivo,"forcado":force},nil
}

func workerTools() []interface{} {
	obj0:=map[string]interface{}{"type":"object","properties":map[string]interface{}{},"additionalProperties":false}
	return []interface{}{
		map[string]interface{}{"name":"exempla_workers_status","description":"Consulta disponibilidade e configuração dos workers locais: Ollama, ComfyUI e TTS.","inputSchema":obj0},
		map[string]interface{}{"name":"exempla_workers_configuracao","description":"Consulta a configuração dos workers locais.","inputSchema":obj0},
		map[string]interface{}{"name":"exempla_workers_configurar","description":"Altera URLs e modelos dos workers sem recompilar o Estúdio.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"modo_gpu":map[string]interface{}{"type":"string"},
			"operacional_url":map[string]interface{}{"type":"string"},
			"operacional_modelo":map[string]interface{}{"type":"string"},
			"visual_url":map[string]interface{}{"type":"string"},
			"audio_url":map[string]interface{}{"type":"string"},
			"audio_modelo":map[string]interface{}{"type":"string"},
			"audio_language_id":map[string]interface{}{"type":"string"},
			"audio_voice":map[string]interface{}{"type":"string"},
		}}},
		map[string]interface{}{"name":"exempla_worker_operacional_executar","description":"Executa a IA operacional local via Ollama, com texto e opcionalmente uma imagem da árvore do Exempla.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"prompt":map[string]interface{}{"type":"string"},
			"imagem_relativa":map[string]interface{}{"type":"string"},
		},"required":[]string{"prompt"}}},
		map[string]interface{}{"name":"exempla_worker_visual_enfileirar","description":"Envia um workflow API JSON do Exempla ao ComfyUI e reserva a GPU para o worker visual.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"workflow_relativo":map[string]interface{}{"type":"string"},
		},"required":[]string{"workflow_relativo"}}},
		map[string]interface{}{"name":"exempla_worker_visual_verificar","description":"Consulta o histórico de um prompt do ComfyUI e libera a reserva lógica da GPU quando concluído.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"prompt_id":map[string]interface{}{"type":"string"},
		}}},
		map[string]interface{}{"name":"exempla_worker_audio_gerar","description":"Gera áudio local via serviço Chatterbox compatível com OpenAI TTS e salva dentro da raiz do Exempla.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{
			"texto":map[string]interface{}{"type":"string"},
			"saida_relativa":map[string]interface{}{"type":"string"},
			"voice":map[string]interface{}{"type":"string"},
			"language_id":map[string]interface{}{"type":"string"},
		},"required":[]string{"texto","saida_relativa"}}},
		map[string]interface{}{"name":"exempla_worker_gpu_liberar","description":"Libera a reserva lógica da GPU; use forcar=true apenas quando o backend pesado já tiver parado.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"forcar":map[string]interface{}{"type":"boolean"}}}},
	}
}
func isWorkerTool(name string)bool{return strings.HasPrefix(name,"exempla_worker")||strings.HasPrefix(name,"exempla_workers")}

func textResult(v interface{},isErr bool)map[string]interface{}{
	b,_:=json.MarshalIndent(v,"","  ")
	return map[string]interface{}{"content":[]interface{}{map[string]interface{}{"type":"text","text":string(b)}},"isError":isErr}
}
func handleWorkerTool(p ToolCallParams)(interface{},error){
	switch p.Name{
	case "exempla_workers_status": return textResult(workersStatus(),false),nil
	case "exempla_workers_configuracao": return textResult(loadWorkersConfig(),false),nil
	case "exempla_workers_configurar":
		cfg,err:=configureWorkers(p.Arguments);if err!=nil{return nil,err};return textResult(cfg,false),nil
	case "exempla_worker_operacional_executar":
		v,err:=runOperational(p.Arguments);if err!=nil{return nil,err};return textResult(v,false),nil
	case "exempla_worker_visual_enfileirar":
		v,err:=queueVisual(p.Arguments);if err!=nil{return nil,err};return textResult(v,false),nil
	case "exempla_worker_visual_verificar":
		v,err:=checkVisual(p.Arguments);if err!=nil{return nil,err};return textResult(v,false),nil
	case "exempla_worker_audio_gerar":
		v,err:=generateAudio(p.Arguments);if err!=nil{return nil,err};return textResult(v,false),nil
	case "exempla_worker_gpu_liberar":
		v,err:=releaseGPU(p.Arguments);if err!=nil{return nil,err};return textResult(v,false),nil
	}
	return nil,fmt.Errorf("worker tool desconhecida")
}

func idValue(raw json.RawMessage)interface{}{var v interface{};_ = json.Unmarshal(raw,&v);return v}

func dispatch(req Request)(interface{},interface{}){
	switch req.Method{
	case "initialize":
		if err:=startCore(req.Params);err!=nil{return nil,map[string]interface{}{"code":-32603,"message":err.Error()}}
		var p map[string]interface{};_ = json.Unmarshal(req.Params,&p)
		proto:="2025-06-18";if x,ok:=p["protocolVersion"].(string);ok&&x!=""{proto=x}
		return map[string]interface{}{"protocolVersion":proto,"capabilities":map[string]interface{}{"tools":map[string]interface{}{"listChanged":false}},"serverInfo":map[string]interface{}{"name":"estudio_exempla","title":"Estúdio Exempla","version":version},"instructions":"Estúdio Exempla v0.40: núcleo validado + camada modular de workers locais."},nil
	case "ping":return map[string]interface{}{},nil
	case "tools/list":
		r,err:=coreRoundTrip("tools/list",map[string]interface{}{});if err!=nil{return nil,map[string]interface{}{"code":-32603,"message":err.Error()}}
		ts,_:=r["tools"].([]interface{})
		ts=append(ts,workerTools()...)
		return map[string]interface{}{"tools":ts},nil
	case "tools/call":
		var p ToolCallParams
		if err:=json.Unmarshal(req.Params,&p);err!=nil{return nil,map[string]interface{}{"code":-32602,"message":"Invalid params"}}
		if isWorkerTool(p.Name){
			v,err:=handleWorkerTool(p)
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
	initParams:=json.RawMessage(`{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"v040-selftest","version":"0.40"}}`)
	if err:=startCore(initParams);err!=nil{fmt.Println("SELFTEST_FAIL core:",err);return}
	r,err:=coreRoundTrip("tools/list",map[string]interface{}{})
	if err!=nil{fmt.Println("SELFTEST_FAIL tools:",err);return}
	coreTools,_:=r["tools"].([]interface{})
	fmt.Println("SELFTEST_OK")
	fmt.Println("Estudio Exempla v"+version)
	fmt.Println("Ferramentas do núcleo:",len(coreTools))
	fmt.Println("Ferramentas de workers:",len(workerTools()))
	fmt.Println("Diretorio de dados:",dataDir)
	fmt.Println("Config workers:",workersConfigPath)
	cfg:=loadWorkersConfig()
	fmt.Println("Modelo operacional:",cfg.Operacional.Model)
	fmt.Println("Backend visual:",cfg.Visual.Backend)
	fmt.Println("Backend audio:",cfg.Audio.Backend)
}

func main(){
	if err:=initPaths();err!=nil{
		fmt.Fprintln(os.Stderr,"Falha ao inicializar:",err)
		os.Exit(2)
	}
	if len(os.Args)>1&&os.Args[1]=="--selftest"{selftest();return}
	_ = strconv.Itoa(os.Getpid())
	serve(os.Stdin,os.Stdout)
}
