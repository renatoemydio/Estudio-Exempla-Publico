
package main

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const version = "0.30"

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

type Audit struct {
	Tipo       string `json:"tipo"`
	Artefato   string `json:"artefato"`
	Resultado  string `json:"resultado"`
	Observacao string `json:"observacao,omitempty"`
	Registrada string `json:"registrada_em"`
	Origem     string `json:"origem"`
}
type Approval struct {
	Gate       string `json:"gate"`
	Resultado  string `json:"resultado"`
	Comentario string `json:"comentario,omitempty"`
	Registrada string `json:"registrada_em"`
	Origem     string `json:"origem"`
}
type Artifact struct {
	Tipo       string `json:"tipo"`
	Caminho    string `json:"caminho_relativo"`
	Status     string `json:"status"`
	Checksum   string `json:"checksum,omitempty"`
	Registrado string `json:"registrado_em"`
}
type Episode struct {
	ID              string           `json:"id"`
	Titulo          string           `json:"titulo,omitempty"`
	Estado          string           `json:"estado"`
	Prioridade      int              `json:"prioridade"`
	Pausado         bool             `json:"pausado"`
	CriadoEm        string           `json:"criado_em"`
	AtualizadoEm    string           `json:"atualizado_em"`
	UltimoComandoID string           `json:"ultimo_comando_id,omitempty"`
	Auditorias      []Audit          `json:"auditorias"`
	Aprovacoes      []Approval       `json:"aprovacoes"`
	Artefatos       []Artifact       `json:"artefatos"`
}
type Command struct {
	ID          string `json:"id"`
	Origem      string `json:"origem"`
	Episodio    string `json:"episodio,omitempty"`
	Tipo        string `json:"tipo"`
	Instrucao   string `json:"instrucao,omitempty"`
	Autorizacao string `json:"autorizacao,omitempty"`
	Prioridade  int    `json:"prioridade"`
	Timestamp   string `json:"timestamp"`
	Fingerprint string `json:"fingerprint"`
}
type Job struct {
	ID         string `json:"id"`
	Episodio   string `json:"episodio,omitempty"`
	Tipo       string `json:"tipo"`
	Instrucao  string `json:"instrucao"`
	Prioridade int    `json:"prioridade"`
	Status     string `json:"status"`
	Worker     string `json:"worker,omitempty"`
	Resultado  string `json:"resultado,omitempty"`
	Erro       string `json:"erro,omitempty"`
	CriadaEm   string `json:"criada_em"`
	Atualizada string `json:"atualizada_em"`
}
type Config struct {
	RaizExempla string `json:"raiz_exempla,omitempty"`
}
type State struct {
	SchemaVersion string             `json:"schema_version"`
	Episodes      map[string]Episode `json:"episodios"`
	Commands      map[string]Command `json:"comandos"`
	Jobs          map[string]Job     `json:"tarefas_operacionais"`
	Config        Config             `json:"configuracao"`
	PausedAll     bool               `json:"pausado_global"`
	UpdatedAt     string             `json:"atualizado_em"`
}
type Event struct {
	Timestamp string      `json:"timestamp"`
	Tipo      string      `json:"tipo"`
	Episodio  string      `json:"episodio,omitempty"`
	ComandoID string      `json:"comando_id,omitempty"`
	TarefaID  string      `json:"tarefa_id,omitempty"`
	Dados     interface{} `json:"dados,omitempty"`
}

var programDir, dataDir, logPath, statePath, eventsPath, backupDir string
var mu sync.Mutex

func now() string { return time.Now().Format(time.RFC3339) }

func chooseDataDir() string {
	if v := strings.TrimSpace(os.Getenv("ESTUDIO_EXEMPLA_DATA_DIR")); v != "" {
		return filepath.Clean(v)
	}
	for i, a := range os.Args {
		if a == "--data-dir" && i+1 < len(os.Args) {
			return filepath.Clean(os.Args[i+1])
		}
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
	backupDir = filepath.Join(dataDir, "Backups")
	if err := os.MkdirAll(backupDir, 0755); err != nil { return err }
	logPath = filepath.Join(dataDir, "estudio_exempla_mcp.log")
	statePath = filepath.Join(dataDir, "estudio_exempla_estado.json")
	eventsPath = filepath.Join(dataDir, "estudio_exempla_eventos.ndjson")
	return nil
}

func logLine(s string) {
	f, err := os.OpenFile(logPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil { return }
	defer f.Close()
	fmt.Fprintf(f, "%s %s\n", now(), s)
}

func appendEvent(ev Event) {
	b, _ := json.Marshal(ev)
	f, err := os.OpenFile(eventsPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0644)
	if err != nil { return }
	defer f.Close()
	_, _ = f.Write(append(b, '\n'))
}

func defaultState() State {
	return State{
		SchemaVersion:"3",
		Episodes:map[string]Episode{},
		Commands:map[string]Command{},
		Jobs:map[string]Job{},
		UpdatedAt:now(),
	}
}

func migrateShape(st *State) {
	if st.Episodes == nil { st.Episodes = map[string]Episode{} }
	if st.Commands == nil { st.Commands = map[string]Command{} }
	if st.Jobs == nil { st.Jobs = map[string]Job{} }
	for id, ep := range st.Episodes {
		if ep.Auditorias == nil { ep.Auditorias = []Audit{} }
		if ep.Aprovacoes == nil { ep.Aprovacoes = []Approval{} }
		if ep.Artefatos == nil { ep.Artefatos = []Artifact{} }
		st.Episodes[id] = ep
	}
	st.SchemaVersion = "3"
}

func loadState() State {
	st := defaultState()
	if b, err := os.ReadFile(statePath); err == nil {
		_ = json.Unmarshal(b, &st)
	}
	migrateShape(&st)
	return st
}

func backupStateIfExists() {
	if _, err := os.Stat(statePath); err != nil { return }
	ts := time.Now().Format("20060102_150405.000")
	dst := filepath.Join(backupDir, "estado_"+ts+".json")
	if b, err := os.ReadFile(statePath); err == nil {
		_ = os.WriteFile(dst, b, 0644)
	}
	// keep latest 30 backups
	ents, _ := os.ReadDir(backupDir)
	type item struct{ name string; mod time.Time }
	var items []item
	for _, e := range ents {
		if e.IsDir() || !strings.HasPrefix(e.Name(),"estado_") || !strings.HasSuffix(e.Name(),".json") { continue }
		info, _ := e.Info()
		if info != nil { items = append(items, item{e.Name(), info.ModTime()}) }
	}
	sort.Slice(items, func(i,j int)bool{return items[i].mod.After(items[j].mod)})
	for i:=30;i<len(items);i++ { _ = os.Remove(filepath.Join(backupDir,items[i].name)) }
}

func saveState(st State) error {
	st.UpdatedAt = now()
	st.SchemaVersion = "3"
	b, err := json.MarshalIndent(st, "", "  ")
	if err != nil { return err }
	backupStateIfExists()
	tmp := statePath + ".tmp"
	if err = os.WriteFile(tmp, b, 0644); err != nil { return err }
	return os.Rename(tmp, statePath)
}

func fingerprint(c Command) string {
	raw := c.Episodio+"|"+c.Tipo+"|"+c.Instrucao+"|"+c.Autorizacao+"|"+strconv.Itoa(c.Prioridade)
	h := sha256.Sum256([]byte(raw))
	return hex.EncodeToString(h[:])
}

var validStates = map[string]bool{
	"ROTEIRO_EM_DESENVOLVIMENTO":true,
	"ROTEIRO_AGUARDANDO_RENATO":true,
	"ROTEIRO_APROVADO":true,
	"AUDIO_CANDIDATO":true,
	"DECUPAGEM_CONSOLIDADA":true,
	"VISUAL_EM_PRODUCAO":true,
	"AUDITORIA_VISUAL_CHATGPT":true,
	"AGUARDANDO_APROVACAO_AV":true,
	"CONVERGENCIA_FINAL":true,
	"FINALIZADO":true,
}
func hasAudit(ep Episode, artifact string) bool {
	for _, a := range ep.Auditorias {
		if strings.EqualFold(a.Artefato, artifact) && a.Resultado=="APROVADA" && a.Origem=="ChatGPT" { return true }
	}
	return false
}
func hasApproval(ep Episode, gate string) bool {
	for _, a := range ep.Aprovacoes {
		if a.Gate==gate && a.Resultado=="APROVADO" { return true }
	}
	return false
}
func transitionAllowed(ep Episode, target string) (bool,string) {
	if !validStates[target] { return false,"estado de destino inválido" }
	if ep.Estado==target { return true,"já está nesse estado" }
	allowed:=map[string][]string{
		"ROTEIRO_EM_DESENVOLVIMENTO":{"ROTEIRO_AGUARDANDO_RENATO"},
		"ROTEIRO_AGUARDANDO_RENATO":{"ROTEIRO_APROVADO","ROTEIRO_EM_DESENVOLVIMENTO"},
		"ROTEIRO_APROVADO":{"AUDIO_CANDIDATO","ROTEIRO_EM_DESENVOLVIMENTO"},
		"AUDIO_CANDIDATO":{"DECUPAGEM_CONSOLIDADA","ROTEIRO_APROVADO"},
		"DECUPAGEM_CONSOLIDADA":{"VISUAL_EM_PRODUCAO"},
		"VISUAL_EM_PRODUCAO":{"AUDITORIA_VISUAL_CHATGPT"},
		"AUDITORIA_VISUAL_CHATGPT":{"AGUARDANDO_APROVACAO_AV","VISUAL_EM_PRODUCAO"},
		"AGUARDANDO_APROVACAO_AV":{"CONVERGENCIA_FINAL","VISUAL_EM_PRODUCAO","AUDIO_CANDIDATO"},
		"CONVERGENCIA_FINAL":{"FINALIZADO","AGUARDANDO_APROVACAO_AV"},
		"FINALIZADO":{},
	}
	ok:=false
	for _, s:=range allowed[ep.Estado] { if s==target {ok=true;break} }
	if !ok { return false,"transição não permitida pelo fluxo" }
	if target=="ROTEIRO_APROVADO" {
		if !hasAudit(ep,"ROTEIRO") { return false,"falta auditoria ChatGPT APROVADA do ROTEIRO" }
		if !hasApproval(ep,"SCRIPT_APPROVAL") { return false,"falta gate SCRIPT_APPROVAL" }
	}
	if target=="CONVERGENCIA_FINAL" {
		if !hasAudit(ep,"IMAGENS") { return false,"falta auditoria ChatGPT APROVADA de IMAGENS" }
		if !hasAudit(ep,"AUDIO") { return false,"falta auditoria ChatGPT APROVADA de AUDIO" }
		if !hasApproval(ep,"AUDIOVISUAL_APPROVAL") { return false,"falta gate AUDIOVISUAL_APPROVAL" }
	}
	if target=="FINALIZADO" {
		for _, art:=range []string{"ROTEIRO","IMAGENS","AUDIO","SRT","PACOTE_FINAL"} {
			if !hasAudit(ep,art) { return false,"falta auditoria ChatGPT APROVADA de "+art }
		}
	}
	return true,"ok"
}

func createEpisode(id,title string,priority int)(Episode,error){
	id=strings.TrimSpace(id); if id==""{return Episode{},fmt.Errorf("episódio obrigatório")}
	if priority<=0{priority=100}
	mu.Lock();defer mu.Unlock()
	st:=loadState()
	if _,ok:=st.Episodes[id];ok{return Episode{},fmt.Errorf("episódio já existe")}
	ep:=Episode{ID:id,Titulo:strings.TrimSpace(title),Estado:"ROTEIRO_EM_DESENVOLVIMENTO",Prioridade:priority,CriadoEm:now(),AtualizadoEm:now(),Auditorias:[]Audit{},Aprovacoes:[]Approval{},Artefatos:[]Artifact{}}
	st.Episodes[id]=ep
	if err:=saveState(st);err!=nil{return Episode{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"EPISODIO_CRIADO",Episodio:id,Dados:ep})
	return ep,nil
}
func getEpisode(id string)(Episode,error){
	mu.Lock();defer mu.Unlock()
	ep,ok:=loadState().Episodes[id];if !ok{return Episode{},fmt.Errorf("episódio não existe")}
	return ep,nil
}
func listEpisodes()[]Episode{
	mu.Lock();defer mu.Unlock()
	st:=loadState();out:=[]Episode{}
	for _,ep:=range st.Episodes{out=append(out,ep)}
	sort.Slice(out,func(i,j int)bool{
		if out[i].Pausado!=out[j].Pausado{return !out[i].Pausado}
		if out[i].Prioridade!=out[j].Prioridade{return out[i].Prioridade<out[j].Prioridade}
		return out[i].ID<out[j].ID
	})
	return out
}
func transitionEpisode(id,target string)(Episode,error){
	mu.Lock();defer mu.Unlock()
	st:=loadState();ep,ok:=st.Episodes[id];if !ok{return Episode{},fmt.Errorf("episódio não existe")}
	ok2,reason:=transitionAllowed(ep,target);if !ok2{return Episode{},fmt.Errorf(reason)}
	old:=ep.Estado;ep.Estado=target;ep.AtualizadoEm=now();st.Episodes[id]=ep
	if err:=saveState(st);err!=nil{return Episode{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"ESTADO_ALTERADO",Episodio:id,Dados:map[string]string{"de":old,"para":target}})
	return ep,nil
}
func registerAudit(id,artifact,result,obs,origin string)(Episode,error){
	if origin!="ChatGPT"&&origin!="LOCAL"{return Episode{},fmt.Errorf("origem deve ser ChatGPT ou LOCAL")}
	if result!="APROVADA"&&result!="REPROVADA"{return Episode{},fmt.Errorf("resultado inválido")}
	mu.Lock();defer mu.Unlock()
	st:=loadState();ep,ok:=st.Episodes[id];if !ok{return Episode{},fmt.Errorf("episódio não existe")}
	kind:="AUDITORIA_CANONICA";if origin=="LOCAL"{kind="CONTROLE_LOCAL"}
	a:=Audit{Tipo:kind,Artefato:strings.ToUpper(strings.TrimSpace(artifact)),Resultado:result,Observacao:obs,Registrada:now(),Origem:origin}
	ep.Auditorias=append(ep.Auditorias,a);ep.AtualizadoEm=now();st.Episodes[id]=ep
	if err:=saveState(st);err!=nil{return Episode{},err}
	appendEvent(Event{Timestamp:now(),Tipo:kind,Episodio:id,Dados:a})
	return ep,nil
}
func registerApproval(id,gate,result,comment string)(Episode,error){
	if gate!="SCRIPT_APPROVAL"&&gate!="AUDIOVISUAL_APPROVAL"{return Episode{},fmt.Errorf("gate inválido")}
	if result!="APROVADO"&&result!="REJEITADO"{return Episode{},fmt.Errorf("resultado inválido")}
	mu.Lock();defer mu.Unlock()
	st:=loadState();ep,ok:=st.Episodes[id];if !ok{return Episode{},fmt.Errorf("episódio não existe")}
	a:=Approval{Gate:gate,Resultado:result,Comentario:comment,Registrada:now(),Origem:"Renato"}
	ep.Aprovacoes=append(ep.Aprovacoes,a);ep.AtualizadoEm=now();st.Episodes[id]=ep
	if err:=saveState(st);err!=nil{return Episode{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"APROVACAO_HUMANA",Episodio:id,Dados:a})
	return ep,nil
}
func registerCommand(c Command)(interface{},error){
	if strings.TrimSpace(c.ID)==""{return nil,fmt.Errorf("id obrigatório")}
	if c.Origem==""{c.Origem="ChatGPT Work"};if c.Prioridade<=0{c.Prioridade=100}
	c.Timestamp=now();c.Fingerprint=fingerprint(c)
	mu.Lock();defer mu.Unlock()
	st:=loadState()
	if ex,ok:=st.Commands[c.ID];ok{
		if ex.Fingerprint!=c.Fingerprint{return nil,fmt.Errorf("ID já existe com conteúdo diferente")}
		return map[string]interface{}{"comando":ex,"duplicado":true},nil
	}
	st.Commands[c.ID]=c
	if ep,ok:=st.Episodes[c.Episodio];ok{ep.UltimoComandoID=c.ID;ep.AtualizadoEm=now();st.Episodes[c.Episodio]=ep}
	if err:=saveState(st);err!=nil{return nil,err}
	appendEvent(Event{Timestamp:now(),Tipo:"COMANDO_REGISTRADO",Episodio:c.Episodio,ComandoID:c.ID,Dados:c})
	return map[string]interface{}{"comando":c,"duplicado":false},nil
}

func configureRoot(root string)(Config,error){
	root=strings.TrimSpace(root);if root==""{return Config{},fmt.Errorf("raiz obrigatória")}
	abs,err:=filepath.Abs(root);if err!=nil{return Config{},err}
	info,err:=os.Stat(abs);if err!=nil{return Config{},fmt.Errorf("raiz não acessível: %v",err)}
	if !info.IsDir(){return Config{},fmt.Errorf("raiz não é uma pasta")}
	mu.Lock();defer mu.Unlock()
	st:=loadState();st.Config.RaizExempla=filepath.Clean(abs)
	if err:=saveState(st);err!=nil{return Config{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"RAIZ_CONFIGURADA",Dados:st.Config})
	return st.Config,nil
}
func getConfig()map[string]interface{}{
	mu.Lock();defer mu.Unlock()
	st:=loadState()
	return map[string]interface{}{"raiz_exempla":st.Config.RaizExempla,"diretorio_dados":dataDir,"diretorio_programa":programDir,"schema":st.SchemaVersion}
}
func safePath(rel string)(string,error){
	mu.Lock();root:=loadState().Config.RaizExempla;mu.Unlock()
	if root==""{return "",fmt.Errorf("raiz do Exempla ainda não configurada")}
	rel=strings.TrimSpace(rel);if rel==""||rel=="."{return root,nil}
	if filepath.IsAbs(rel){return "",fmt.Errorf("use caminho relativo à raiz do Exempla")}
	clean:=filepath.Clean(rel)
	if clean==".."||strings.HasPrefix(clean,".."+string(os.PathSeparator)){return "",fmt.Errorf("caminho fora da raiz não permitido")}
	full:=filepath.Join(root,clean)
	r2,err:=filepath.Rel(root,full);if err!=nil{return "",err}
	if r2==".."||strings.HasPrefix(r2,".."+string(os.PathSeparator)){return "",fmt.Errorf("caminho fora da raiz não permitido")}
	return full,nil
}
func fsMkdir(rel string)(map[string]interface{},error){
	full,err:=safePath(rel);if err!=nil{return nil,err}
	if err=os.MkdirAll(full,0755);err!=nil{return nil,err}
	appendEvent(Event{Timestamp:now(),Tipo:"FS_CRIAR_PASTA",Dados:map[string]string{"caminho":rel}})
	return map[string]interface{}{"ok":true,"caminho_relativo":rel,"caminho_absoluto":full},nil
}
func fsWrite(rel,content string,overwrite bool)(map[string]interface{},error){
	full,err:=safePath(rel);if err!=nil{return nil,err}
	if err=os.MkdirAll(filepath.Dir(full),0755);err!=nil{return nil,err}
	if !overwrite{if _,e:=os.Stat(full);e==nil{return nil,fmt.Errorf("arquivo já existe; use sobrescrever=true somente se autorizado")}}
	if err=os.WriteFile(full,[]byte(content),0644);err!=nil{return nil,err}
	h:=sha256.Sum256([]byte(content))
	appendEvent(Event{Timestamp:now(),Tipo:"FS_ESCREVER_TEXTO",Dados:map[string]interface{}{"caminho":rel,"bytes":len(content)}})
	return map[string]interface{}{"ok":true,"caminho_relativo":rel,"bytes":len(content),"sha256":hex.EncodeToString(h[:])},nil
}
func fsRead(rel string,max int)(map[string]interface{},error){
	full,err:=safePath(rel);if err!=nil{return nil,err}
	b,err:=os.ReadFile(full);if err!=nil{return nil,err}
	if max<=0{max=200000};truncated:=false
	if len(b)>max{b=b[:max];truncated=true}
	return map[string]interface{}{"caminho_relativo":rel,"conteudo":string(b),"bytes_retornados":len(b),"truncado":truncated},nil
}
func fsList(rel string)([]map[string]interface{},error){
	full,err:=safePath(rel);if err!=nil{return nil,err}
	ents,err:=os.ReadDir(full);if err!=nil{return nil,err}
	out:=[]map[string]interface{}{}
	for _,e:=range ents{
		info,_:=e.Info();item:=map[string]interface{}{"nome":e.Name(),"pasta":e.IsDir()}
		if info!=nil{item["bytes"]=info.Size();item["modificado_em"]=info.ModTime().Format(time.RFC3339)}
		out=append(out,item)
	}
	return out,nil
}
func registerArtifact(id,kind,rel,status,checksum string)(Episode,error){
	if strings.TrimSpace(kind)==""||strings.TrimSpace(rel)==""{return Episode{},fmt.Errorf("tipo e caminho são obrigatórios")}
	if _,err:=safePath(rel);err!=nil{return Episode{},err}
	mu.Lock();defer mu.Unlock()
	st:=loadState();ep,ok:=st.Episodes[id];if !ok{return Episode{},fmt.Errorf("episódio não existe")}
	a:=Artifact{Tipo:strings.ToUpper(kind),Caminho:filepath.Clean(rel),Status:strings.ToUpper(status),Checksum:checksum,Registrado:now()}
	ep.Artefatos=append(ep.Artefatos,a);ep.AtualizadoEm=now();st.Episodes[id]=ep
	if err:=saveState(st);err!=nil{return Episode{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"ARTEFATO_REGISTRADO",Episodio:id,Dados:a})
	return ep,nil
}

func createJob(id,ep,kind,instruction string,priority int)(Job,error){
	id=strings.TrimSpace(id);if id==""{return Job{},fmt.Errorf("id obrigatório")}
	if strings.TrimSpace(kind)==""||strings.TrimSpace(instruction)==""{return Job{},fmt.Errorf("tipo e instrução são obrigatórios")}
	if priority<=0{priority=100}
	mu.Lock();defer mu.Unlock()
	st:=loadState();if _,ok:=st.Jobs[id];ok{return Job{},fmt.Errorf("tarefa já existe")}
	if ep!=""{if _,ok:=st.Episodes[ep];!ok{return Job{},fmt.Errorf("episódio não existe")}}
	j:=Job{ID:id,Episodio:ep,Tipo:kind,Instrucao:instruction,Prioridade:priority,Status:"PENDENTE",CriadaEm:now(),Atualizada:now()}
	st.Jobs[id]=j;if err:=saveState(st);err!=nil{return Job{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"TAREFA_CRIADA",Episodio:ep,TarefaID:id,Dados:j})
	return j,nil
}
func listJobs(status string)[]Job{
	mu.Lock();defer mu.Unlock();st:=loadState();out:=[]Job{}
	for _,j:=range st.Jobs{if status==""||j.Status==status{out=append(out,j)}}
	sort.Slice(out,func(i,j int)bool{if out[i].Prioridade!=out[j].Prioridade{return out[i].Prioridade<out[j].Prioridade};return out[i].CriadaEm<out[j].CriadaEm})
	return out
}
func claimNext(worker string)(interface{},error){
	if strings.TrimSpace(worker)==""{worker="Work Desktop"}
	mu.Lock();defer mu.Unlock();st:=loadState()
	if st.PausedAll{return map[string]interface{}{"tarefa":nil,"motivo":"produção pausada globalmente"},nil}
	candidates:=[]Job{}
	for _,j:=range st.Jobs{
		if j.Status!="PENDENTE"{continue}
		if j.Episodio!=""{if ep,ok:=st.Episodes[j.Episodio];ok&&ep.Pausado{continue}}
		candidates=append(candidates,j)
	}
	if len(candidates)==0{return map[string]interface{}{"tarefa":nil,"motivo":"nenhuma tarefa pendente disponível"},nil}
	sort.Slice(candidates,func(i,j int)bool{if candidates[i].Prioridade!=candidates[j].Prioridade{return candidates[i].Prioridade<candidates[j].Prioridade};return candidates[i].CriadaEm<candidates[j].CriadaEm})
	j:=candidates[0];j.Status="EM_EXECUCAO";j.Worker=worker;j.Atualizada=now();st.Jobs[j.ID]=j
	if err:=saveState(st);err!=nil{return nil,err}
	appendEvent(Event{Timestamp:now(),Tipo:"TAREFA_REIVINDICADA",Episodio:j.Episodio,TarefaID:j.ID,Dados:j})
	return j,nil
}
func updateJob(id,status,result,errtxt string)(Job,error){
	valid:=map[string]bool{"PENDENTE":true,"EM_EXECUCAO":true,"CONCLUIDA":true,"FALHOU":true,"CANCELADA":true}
	if !valid[status]{return Job{},fmt.Errorf("status de tarefa inválido")}
	mu.Lock();defer mu.Unlock();st:=loadState();j,ok:=st.Jobs[id];if !ok{return Job{},fmt.Errorf("tarefa não existe")}
	j.Status=status;j.Resultado=result;j.Erro=errtxt;j.Atualizada=now();st.Jobs[id]=j
	if err:=saveState(st);err!=nil{return Job{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"TAREFA_ATUALIZADA",Episodio:j.Episodio,TarefaID:id,Dados:j})
	return j,nil
}
func pauseEpisode(id string,paused bool)(Episode,error){
	mu.Lock();defer mu.Unlock();st:=loadState();ep,ok:=st.Episodes[id];if !ok{return Episode{},fmt.Errorf("episódio não existe")}
	ep.Pausado=paused;ep.AtualizadoEm=now();st.Episodes[id]=ep
	if err:=saveState(st);err!=nil{return Episode{},err}
	appendEvent(Event{Timestamp:now(),Tipo:"PAUSA_EPISODIO",Episodio:id,Dados:map[string]bool{"pausado":paused}})
	return ep,nil
}
func pauseAll(paused bool)(State,error){
	mu.Lock();defer mu.Unlock();st:=loadState();st.PausedAll=paused
	if err:=saveState(st);err!=nil{return st,err}
	appendEvent(Event{Timestamp:now(),Tipo:"PAUSA_GLOBAL",Dados:map[string]bool{"pausado":paused}})
	return st,nil
}

func importLegacy(folder string)(map[string]interface{},error){
	folder=strings.TrimSpace(folder);if folder==""{return nil,fmt.Errorf("pasta de origem obrigatória")}
	srcState:=filepath.Join(folder,"estudio_exempla_estado.json")
	b,err:=os.ReadFile(srcState);if err!=nil{return nil,fmt.Errorf("não foi possível ler estado legado: %v",err)}
	var imported State
	if err=json.Unmarshal(b,&imported);err!=nil{return nil,fmt.Errorf("estado legado inválido: %v",err)}
	migrateShape(&imported)
	mu.Lock();defer mu.Unlock()
	current:=loadState()
	if len(current.Episodes)>0||len(current.Commands)>0||len(current.Jobs)>0{
		return nil,fmt.Errorf("diretório de dados atual não está vazio; importação automática recusada para evitar sobrescrita")
	}
	if err:=saveState(imported);err!=nil{return nil,err}
	srcEvents:=filepath.Join(folder,"estudio_exempla_eventos.ndjson")
	if eb,er:=os.ReadFile(srcEvents);er==nil{_ = os.WriteFile(eventsPath,eb,0644)}
	appendEvent(Event{Timestamp:now(),Tipo:"MIGRACAO_LEGADO",Dados:map[string]string{"origem":folder,"destino":dataDir}})
	return map[string]interface{}{"ok":true,"origem":folder,"destino":dataDir,"episodios":len(imported.Episodes),"comandos":len(imported.Commands),"tarefas":len(imported.Jobs)},nil
}

func status()map[string]interface{}{
	mu.Lock();defer mu.Unlock();st:=loadState()
	byState:=map[string]int{};byJob:=map[string]int{}
	for _,e:=range st.Episodes{byState[e.Estado]++}
	for _,j:=range st.Jobs{byJob[j.Status]++}
	return map[string]interface{}{
		"aplicacao":"Estúdio Exempla","versao":version,"estado":"ATIVO",
		"diretorio_programa":programDir,"diretorio_dados":dataDir,
		"persistencia":statePath,"eventos":eventsPath,"backups":backupDir,
		"raiz_exempla":st.Config.RaizExempla,"schema":st.SchemaVersion,
		"pausado_global":st.PausedAll,"episodios_total":len(st.Episodes),"por_estado":byState,
		"tarefas_total":len(st.Jobs),"tarefas_por_status":byJob,
	}
}

func schema0()map[string]interface{}{return map[string]interface{}{"type":"object","properties":map[string]interface{}{},"additionalProperties":false}}
func toolsList()map[string]interface{}{
	return map[string]interface{}{"tools":[]interface{}{
		map[string]interface{}{"name":"exempla_status","description":"Consulta o estado global do Estúdio.","inputSchema":schema0()},
		map[string]interface{}{"name":"exempla_configurar_raiz","description":"Configura a raiz canônica do Exempla.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"raiz":map[string]interface{}{"type":"string"}},"required":[]string{"raiz"}}},
		map[string]interface{}{"name":"exempla_configuracao","description":"Consulta configuração, diretório do programa e diretório persistente de dados.","inputSchema":schema0()},
		map[string]interface{}{"name":"exempla_importar_estado_legado","description":"Importa uma única vez o estado de uma versão anterior para o diretório estável de dados. Só funciona se o estado atual estiver vazio.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"pasta_origem":map[string]interface{}{"type":"string"}},"required":[]string{"pasta_origem"}}},

		map[string]interface{}{"name":"exempla_criar_episodio","description":"Cria episódio.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"},"titulo":map[string]interface{}{"type":"string"},"prioridade":map[string]interface{}{"type":"integer"}},"required":[]string{"episodio"}}},
		map[string]interface{}{"name":"exempla_obter_episodio","description":"Obtém episódio.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"}},"required":[]string{"episodio"}}},
		map[string]interface{}{"name":"exempla_listar_episodios","description":"Lista episódios.","inputSchema":schema0()},
		map[string]interface{}{"name":"exempla_transicionar_estado","description":"Transiciona estado aplicando regras e gates.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"},"estado":map[string]interface{}{"type":"string"}},"required":[]string{"episodio","estado"}}},
		map[string]interface{}{"name":"exempla_registrar_auditoria","description":"Registra auditoria canônica ChatGPT ou controle local.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"},"artefato":map[string]interface{}{"type":"string"},"resultado":map[string]interface{}{"type":"string"},"observacao":map[string]interface{}{"type":"string"},"origem":map[string]interface{}{"type":"string"}},"required":[]string{"episodio","artefato","resultado","origem"}}},
		map[string]interface{}{"name":"exempla_registrar_aprovacao","description":"Registra gate humano.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"},"gate":map[string]interface{}{"type":"string"},"resultado":map[string]interface{}{"type":"string"},"comentario":map[string]interface{}{"type":"string"}},"required":[]string{"episodio","gate","resultado"}}},
		map[string]interface{}{"name":"exempla_registrar_comando","description":"Registra comando idempotente.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"id":map[string]interface{}{"type":"string"},"origem":map[string]interface{}{"type":"string"},"episodio":map[string]interface{}{"type":"string"},"tipo":map[string]interface{}{"type":"string"},"instrucao":map[string]interface{}{"type":"string"},"autorizacao":map[string]interface{}{"type":"string"},"prioridade":map[string]interface{}{"type":"integer"}},"required":[]string{"id","tipo"}}},
		map[string]interface{}{"name":"exempla_registrar_artefato","description":"Registra artefato e caminho relativo.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"},"tipo":map[string]interface{}{"type":"string"},"caminho_relativo":map[string]interface{}{"type":"string"},"status":map[string]interface{}{"type":"string"},"checksum":map[string]interface{}{"type":"string"}},"required":[]string{"episodio","tipo","caminho_relativo","status"}}},

		map[string]interface{}{"name":"exempla_criar_tarefa_operacional","description":"Cria tarefa operacional.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"id":map[string]interface{}{"type":"string"},"episodio":map[string]interface{}{"type":"string"},"tipo":map[string]interface{}{"type":"string"},"instrucao":map[string]interface{}{"type":"string"},"prioridade":map[string]interface{}{"type":"integer"}},"required":[]string{"id","tipo","instrucao"}}},
		map[string]interface{}{"name":"exempla_listar_tarefas_operacionais","description":"Lista tarefas operacionais.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"status":map[string]interface{}{"type":"string"}}}},
		map[string]interface{}{"name":"exempla_reivindicar_proxima_tarefa","description":"Reivindica atomicamente a próxima tarefa disponível.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"worker":map[string]interface{}{"type":"string"}}}},
		map[string]interface{}{"name":"exempla_atualizar_tarefa","description":"Atualiza tarefa operacional.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"id":map[string]interface{}{"type":"string"},"status":map[string]interface{}{"type":"string"},"resultado":map[string]interface{}{"type":"string"},"erro":map[string]interface{}{"type":"string"}},"required":[]string{"id","status"}}},

		map[string]interface{}{"name":"exempla_fs_criar_pasta","description":"Cria pasta dentro da raiz autorizada.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"caminho_relativo":map[string]interface{}{"type":"string"}},"required":[]string{"caminho_relativo"}}},
		map[string]interface{}{"name":"exempla_fs_escrever_texto","description":"Escreve texto dentro da raiz autorizada.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"caminho_relativo":map[string]interface{}{"type":"string"},"conteudo":map[string]interface{}{"type":"string"},"sobrescrever":map[string]interface{}{"type":"boolean"}},"required":[]string{"caminho_relativo","conteudo"}}},
		map[string]interface{}{"name":"exempla_fs_ler_texto","description":"Lê texto dentro da raiz autorizada.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"caminho_relativo":map[string]interface{}{"type":"string"},"max_bytes":map[string]interface{}{"type":"integer"}},"required":[]string{"caminho_relativo"}}},
		map[string]interface{}{"name":"exempla_fs_listar","description":"Lista pasta dentro da raiz autorizada.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"caminho_relativo":map[string]interface{}{"type":"string"}}}},
		map[string]interface{}{"name":"exempla_pausar_episodio","description":"Pausa ou retoma episódio.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"episodio":map[string]interface{}{"type":"string"},"pausado":map[string]interface{}{"type":"boolean"}},"required":[]string{"episodio","pausado"}}},
		map[string]interface{}{"name":"exempla_pausar_tudo","description":"Pausa ou retoma globalmente.","inputSchema":map[string]interface{}{"type":"object","properties":map[string]interface{}{"pausado":map[string]interface{}{"type":"boolean"}},"required":[]string{"pausado"}}},
	}}
}

func textResult(v interface{},isErr bool)map[string]interface{}{b,_:=json.MarshalIndent(v,"","  ");return map[string]interface{}{"content":[]interface{}{map[string]interface{}{"type":"text","text":string(b)}},"isError":isErr}}
func sval(m map[string]interface{},k string)string{if v,ok:=m[k].(string);ok{return v};return ""}
func ival(m map[string]interface{},k string)int{if v,ok:=m[k].(float64);ok{return int(v)};return 0}
func bval(m map[string]interface{},k string)bool{if v,ok:=m[k].(bool);ok{return v};return false}

func dispatch(r Request)(interface{},interface{}){
	switch r.Method{
	case "initialize":
		var p map[string]interface{};_ = json.Unmarshal(r.Params,&p)
		proto:="2025-06-18";if x,ok:=p["protocolVersion"].(string);ok&&x!=""{proto=x}
		return map[string]interface{}{"protocolVersion":proto,"capabilities":map[string]interface{}{"tools":map[string]interface{}{"listChanged":false}},"serverInfo":map[string]interface{}{"name":"estudio_exempla","title":"Estúdio Exempla","version":version}},nil
	case "ping":return map[string]interface{}{},nil
	case "tools/list":return toolsList(),nil
	case "tools/call":
		var p struct{Name string `json:"name"`; Arguments map[string]interface{} `json:"arguments"`}
		if err:=json.Unmarshal(r.Params,&p);err!=nil{return nil,map[string]interface{}{"code":-32602,"message":"Invalid params"}}
		a:=p.Arguments;var v interface{};var err error
		switch p.Name{
		case "exempla_status":v=status()
		case "exempla_configurar_raiz":v,err=configureRoot(sval(a,"raiz"))
		case "exempla_configuracao":v=getConfig()
		case "exempla_importar_estado_legado":v,err=importLegacy(sval(a,"pasta_origem"))

		case "exempla_criar_episodio":v,err=createEpisode(sval(a,"episodio"),sval(a,"titulo"),ival(a,"prioridade"))
		case "exempla_obter_episodio":v,err=getEpisode(sval(a,"episodio"))
		case "exempla_listar_episodios":v=listEpisodes()
		case "exempla_transicionar_estado":v,err=transitionEpisode(sval(a,"episodio"),sval(a,"estado"))
		case "exempla_registrar_auditoria":v,err=registerAudit(sval(a,"episodio"),sval(a,"artefato"),sval(a,"resultado"),sval(a,"observacao"),sval(a,"origem"))
		case "exempla_registrar_aprovacao":v,err=registerApproval(sval(a,"episodio"),sval(a,"gate"),sval(a,"resultado"),sval(a,"comentario"))
		case "exempla_registrar_comando":v,err=registerCommand(Command{ID:sval(a,"id"),Origem:sval(a,"origem"),Episodio:sval(a,"episodio"),Tipo:sval(a,"tipo"),Instrucao:sval(a,"instrucao"),Autorizacao:sval(a,"autorizacao"),Prioridade:ival(a,"prioridade")})
		case "exempla_registrar_artefato":v,err=registerArtifact(sval(a,"episodio"),sval(a,"tipo"),sval(a,"caminho_relativo"),sval(a,"status"),sval(a,"checksum"))

		case "exempla_criar_tarefa_operacional":v,err=createJob(sval(a,"id"),sval(a,"episodio"),sval(a,"tipo"),sval(a,"instrucao"),ival(a,"prioridade"))
		case "exempla_listar_tarefas_operacionais":v=listJobs(sval(a,"status"))
		case "exempla_reivindicar_proxima_tarefa":v,err=claimNext(sval(a,"worker"))
		case "exempla_atualizar_tarefa":v,err=updateJob(sval(a,"id"),sval(a,"status"),sval(a,"resultado"),sval(a,"erro"))

		case "exempla_fs_criar_pasta":v,err=fsMkdir(sval(a,"caminho_relativo"))
		case "exempla_fs_escrever_texto":v,err=fsWrite(sval(a,"caminho_relativo"),sval(a,"conteudo"),bval(a,"sobrescrever"))
		case "exempla_fs_ler_texto":v,err=fsRead(sval(a,"caminho_relativo"),ival(a,"max_bytes"))
		case "exempla_fs_listar":v,err=fsList(sval(a,"caminho_relativo"))
		case "exempla_pausar_episodio":v,err=pauseEpisode(sval(a,"episodio"),bval(a,"pausado"))
		case "exempla_pausar_tudo":v,err=pauseAll(bval(a,"pausado"))
		default:err=fmt.Errorf("ferramenta desconhecida")
		}
		if err!=nil{return textResult(map[string]string{"erro":err.Error()},true),nil}
		return textResult(v,false),nil
	}
	return nil,map[string]interface{}{"code":-32601,"message":"Method not found"}
}

func idValue(raw json.RawMessage)interface{}{var v interface{};_ = json.Unmarshal(raw,&v);return v}
func serve(rd io.Reader,wr io.Writer){
	sc:=bufio.NewScanner(rd);sc.Buffer(make([]byte,4096),1024*1024)
	enc:=json.NewEncoder(wr);enc.SetEscapeHTML(false)
	for sc.Scan(){
		line:=strings.TrimSpace(sc.Text());if line==""{continue}
		logLine("IN "+line)
		var r Request;if err:=json.Unmarshal([]byte(line),&r);err!=nil{logLine("BAD_JSON "+err.Error());continue}
		if len(r.ID)==0{logLine("NOTIFICATION "+r.Method);continue}
		res,rpcErr:=dispatch(r)
		resp:=Response{JSONRPC:"2.0",ID:idValue(r.ID),Result:res,Error:rpcErr};if rpcErr!=nil{resp.Result=nil}
		b,_:=json.Marshal(resp);logLine("OUT "+string(b));_ = enc.Encode(resp)
	}
}

func selftest(){
	if err:=initPaths();err!=nil{fmt.Println("SELFTEST_FAIL:",err);return}
	inp:=strings.Join([]string{
		`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}`,
		`{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}`,
		`{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"exempla_status","arguments":{}}}`,
	},"\n")+"\n"
	var out strings.Builder;serve(strings.NewReader(inp),&out)
	fmt.Println("SELFTEST_OK")
	fmt.Println("Estudio Exempla v"+version)
	fmt.Println("Diretorio de dados:",dataDir)
	fmt.Println(out.String())
}
func main(){
	if err:=initPaths();err!=nil{
		fmt.Fprintln(os.Stderr,"Falha ao inicializar:",err)
		os.Exit(2)
	}
	if len(os.Args)>1&&os.Args[1]=="--selftest"{selftest();return}
	logLine("START version="+version+" pid="+strconv.Itoa(os.Getpid())+" program="+programDir+" data="+dataDir)
	serve(os.Stdin,os.Stdout)
}
