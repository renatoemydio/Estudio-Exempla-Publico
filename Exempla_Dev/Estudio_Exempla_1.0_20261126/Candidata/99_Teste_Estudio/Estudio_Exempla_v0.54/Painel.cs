using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Reflection;
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

static class Program
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string className, string title);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);

    [STAThread]
    static void Main(string[] args)
    {
        string isolatedRoot = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\.."));
        bool ensaio = File.Exists(Path.Combine(isolatedRoot, "ISOLATED_VALIDATION.json"));
        string evidencia = null;
        if (ensaio) {
            string dados = Environment.GetEnvironmentVariable("ESTUDIO_EXEMPLA_DATA_DIR");
            if (String.IsNullOrEmpty(dados)) {
                string perfil = Path.Combine(isolatedRoot,"perfil_estudio.json");
                var cfg = File.Exists(perfil) ? new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(perfil)) : new Dictionary<string,object>();
                dados = Path.Combine(isolatedRoot,cfg.ContainsKey("dados") ? Convert.ToString(cfg["dados"]) : @"99_Work\01_Controle\Estudio");
            }
            Environment.SetEnvironmentVariable("ESTUDIO_EXEMPLA_DATA_DIR", dados);
            if (args.Contains("--verificar-apresentacao"))
                evidencia = Path.Combine(Directory.GetParent(isolatedRoot).FullName, @"Validacao\Painel_1_0.json");
        }
        bool first;
        using (var instance = new Mutex(true, ensaio ? @"Local\Exempla_Painel_Ensaio_v1" : @"Local\Exempla_Painel_Operador_v1", out first))
        {
            if (!first)
            {
                var window = FindWindow(null, Dashboard.Title + (ensaio ? " — ensaio" : ""));
                if (window != IntPtr.Zero) { ShowWindow(window, 9); SetForegroundWindow(window); }
                return;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            string dadosSessao = Environment.GetEnvironmentVariable("ESTUDIO_EXEMPLA_DATA_DIR");
            if (String.IsNullOrWhiteSpace(dadosSessao)) dadosSessao = Path.Combine(isolatedRoot,@"99_Work\01_Controle\Estudio");
            Directory.CreateDirectory(dadosSessao);
            var caminhoSessao = Path.Combine(dadosSessao,"sessao_painel.json");
            var temporario = caminhoSessao + "." + Process.GetCurrentProcess().Id + ".tmp";
            var sessao = new { pid=Process.GetCurrentProcess().Id, raiz=isolatedRoot, versao=typeof(Program).Assembly.GetName().Version.ToString() };
            File.WriteAllText(temporario,new JavaScriptSerializer().Serialize(sessao),new UTF8Encoding(false));
            if (File.Exists(caminhoSessao)) File.Replace(temporario,caminhoSessao,null);
            else File.Move(temporario,caminhoSessao);
            try { Application.Run(new Dashboard(evidencia)); }
            finally { File.Delete(caminhoSessao); }
        }
    }
}

sealed class Dashboard : Form
{
    public const string Title = "Estúdio Exempla | Painel de operação";
    static string Python { get { return PerfilEstudio.Python(); } }
    static readonly Color Background = Color.FromArgb(22, 24, 26);
    static readonly Color Surface = Color.FromArgb(34, 37, 40);
    static readonly Color TextColor = Color.FromArgb(245, 241, 233);
    static readonly Color Muted = Color.FromArgb(185, 191, 195);
    static readonly Color Gold = Color.FromArgb(236, 200, 128);
    static readonly Color Green = Color.FromArgb(157, 219, 178);
    static readonly Color Alert = Color.FromArgb(255, 177, 153);
    readonly string app = AppDomain.CurrentDomain.BaseDirectory;
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 4000 };
    readonly Button pause, resume;
    readonly Label operation, connection, graphics, opDetail, connectionDetail, graphicsDetail;
    readonly Label queueTitle, feedback, updated;
    readonly ToolTip detalhesDoPainel = new ToolTip();
    readonly DataGridView queue;
    long revision = 0;
    bool readable, paused, refreshing, writing;
    long viewEpoch;
    DateTime nextMotorStart;
    readonly bool isolated = !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("ESTUDIO_EXEMPLA_DATA_DIR"));

    public Dashboard(string evidencia)
    {
        Text = Title;
        if (isolated) Text += " — ensaio";
        BackColor = Background;
        ForeColor = TextColor;
        Font = new Font("Segoe UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(1020, 690);
        MinimumSize = new Size(880, 580);

        var root = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(28, 25, 28, 17),
            ColumnCount = 1, RowCount = 6 };
        root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 82));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 133));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 59));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 48));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 45));
        Controls.Add(root);

        var header = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 2, Margin = Padding.Empty };
        header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        header.RowStyles.Add(new RowStyle(SizeType.Absolute, 44));
        header.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
        header.Controls.Add(Label("Estúdio Exempla", 24, Gold, true), 0, 0);
        header.Controls.Add(Label("Painel de operação", 12, Muted), 0, 1);
        root.Controls.Add(header, 0, 0);

        var cards = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, Margin = Padding.Empty };
        cards.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 32));
        cards.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 34));
        cards.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 34));
        cards.Controls.Add(Card("Operação", out operation, out opDetail), 0, 0);
        cards.Controls.Add(Card("ChatGPT", out connection, out connectionDetail), 1, 0);
        var last = Card("Placa de vídeo", out graphics, out graphicsDetail);
        last.Margin = new Padding(0, 0, 0, 12);
        cards.Controls.Add(last, 2, 0);
        root.Controls.Add(cards, 0, 1);

        var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, Margin = Padding.Empty, WrapContents = false,
            Padding = new Padding(0, 7, 0, 0) };
        pause = MakeButton("Pausar e liberar GPU", true, async () => await Change(true));
        resume = MakeButton("Retomar", true, async () => await Change(false));
        var refresh = MakeButton("Atualizar estado", false, async () => await RefreshStatus());
        var encerrar = MakeButton("Encerrar sessão", false, async () => {
            if (!readable || writing) return;
            writing = true;
            try { await Task.Run(() => Call("encerrar " + revision)); Close(); }
            catch (Exception error) { ShowError(error); }
            finally { writing = false; }
        });
        actions.Controls.AddRange(new Control[] { pause, resume, refresh, encerrar });
        root.Controls.Add(actions, 0, 2);
        queueTitle = Label("Fila de produção", 14, TextColor, true);
        queueTitle.TextAlign = ContentAlignment.MiddleLeft;
        root.Controls.Add(queueTitle, 0, 3);

        queue = new DataGridView { Dock = DockStyle.Fill, BackgroundColor = Surface, BorderStyle = BorderStyle.None,
            ReadOnly = true, AllowUserToAddRows = false, AllowUserToDeleteRows = false, AllowUserToResizeRows = false,
            AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill, RowHeadersVisible = false,
            SelectionMode = DataGridViewSelectionMode.FullRowSelect, MultiSelect = false, EnableHeadersVisualStyles = false,
            ColumnHeadersHeight = 38, RowTemplate = { Height = 37 }, GridColor = Color.FromArgb(56, 60, 63),
            Margin = Padding.Empty, TabStop = true, AccessibleName = "Fila de produção do Estúdio" };
        queue.ColumnHeadersDefaultCellStyle = new DataGridViewCellStyle { BackColor = Surface, ForeColor = Gold,
            SelectionBackColor = Surface, SelectionForeColor = Gold, Font = new Font("Segoe UI Semibold", 10) };
        queue.DefaultCellStyle = new DataGridViewCellStyle { BackColor = Background, ForeColor = TextColor,
            SelectionBackColor = Color.FromArgb(64, 55, 42), SelectionForeColor = TextColor, Padding = new Padding(6, 0, 0, 0) };
        queue.AlternatingRowsDefaultCellStyle.BackColor = Surface;
        AddColumn("Tarefa", 49); AddColumn("Episódio", 10); AddColumn("Tipo", 23); AddColumn("Situação", 18);
        root.Controls.Add(queue, 0, 4);

        var footer = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, Margin = Padding.Empty };
        footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 72));
        footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 28));
        feedback = Label("", 10, Muted);
        feedback.TextAlign = ContentAlignment.MiddleLeft;
        updated = Label("", 9, Muted);
        updated.TextAlign = ContentAlignment.MiddleRight;
        footer.Controls.Add(feedback, 0, 0);
        footer.Controls.Add(updated, 1, 0);
        root.Controls.Add(footer, 0, 5);
        UpdateButtons();
        timer.Tick += async (sender, args) => await RefreshStatus();
        Shown += async (sender, args) => {
            timer.Start();
            await RefreshStatus();
            if (evidencia != null) {
                timer.Stop();
                var serializer = new JavaScriptSerializer();
                var casos = new List<object>();
                var dados = new { versao=Assembly.GetExecutingAssembly().GetName().Version.ToString(), titulo=Text,
                    leu_o_estado=readable, operacao=operation.Text, detalhes=opDetail.Text, conexao=connection.Text,
                    detalhe_conexao=connectionDetail.Text, recurso=graphics.Text, linhas=queue.Rows.Count,
                    estados_em_ensaio=casos };
                var caminho=Path.Combine(Path.GetDirectoryName(evidencia),"Estados_de_painel_ensaio.json");
                if (File.Exists(caminho)) {
                    foreach (var c in serializer.Deserialize<List<Dictionary<string,object>>>(File.ReadAllText(caminho))) {
                        ShowStatus(c);
                        Refresh();
                        casos.Add(new { situacao=Meta(Child(c,"producao"),"situacao_producao"),
                            exibido=operation.Text, detalhe=opDetail.Text, mensagem=feedback.Text,
                            acao=opDetail.AccessibleDescription, canais=connectionDetail.AccessibleDescription,
                            fila=String.Join(" ",queue.Rows.Cast<DataGridViewRow>().Select(r => Convert.ToString(r.Cells[0].Value))) });
                    }
                }
                File.WriteAllText(evidencia,serializer.Serialize(dados),new UTF8Encoding(false));
                Close();
            }
        };
        FormClosed += (sender, args) => { timer.Dispose(); detalhesDoPainel.Dispose(); };
    }

    static Label Label(string value, float size, Color color, bool bold = false)
    {
        return new Label { Text = value, ForeColor = color, Dock = DockStyle.Fill, AutoEllipsis = true,
            Margin = Padding.Empty, Font = new Font(bold ? "Segoe UI Semibold" : "Segoe UI", size) };
    }

    static Control Card(string name, out Label value, out Label description)
    {
        var panel = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = Surface, Padding = new Padding(14, 10, 14, 5),
            Margin = new Padding(0, 0, 12, 12), RowCount = 3, ColumnCount = 1 };
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        panel.RowStyles.Add(new RowStyle(SizeType.Absolute, 24));
        panel.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        panel.Controls.Add(Label(name, 10, Muted, true), 0, 0);
        value = Label("Consultando…", 14, TextColor, true);
        description = Label("", 10, Muted);
        panel.Controls.Add(value, 0, 1);
        panel.Controls.Add(description, 0, 2);
        return panel;
    }

    static Button MakeButton(string text, bool primary, Action click)
    {
        var button = new Button { Text = text, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            MinimumSize = new Size(110, 38), Padding = new Padding(9, 0, 9, 0), Margin = new Padding(0, 0, 10, 0),
            FlatStyle = FlatStyle.Flat, BackColor = primary ? Gold : Surface, ForeColor = primary ? Background : TextColor,
            Font = new Font("Segoe UI Semibold", 10) };
        button.FlatAppearance.BorderColor = primary ? Gold : Muted;
        button.Click += (sender, args) => click();
        return button;
    }

    void AddColumn(string name, float weight)
    {
        queue.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = name, FillWeight = weight,
            SortMode = DataGridViewColumnSortMode.NotSortable });
    }

    void StartMotor()
    {
        if (isolated || paused || DateTime.UtcNow < nextMotorStart) return;
        nextMotorStart = DateTime.UtcNow.AddSeconds(60);
        try
        {
            var info = new ProcessStartInfo(Python, "-B \"" + Path.Combine(app, "controle_operador.py") + "\" motor")
                { WorkingDirectory = app, CreateNoWindow = true, UseShellExecute = false };
            using (var process = Process.Start(info)) { }
        }
        catch (Exception error) { ShowError(error); }
    }

    Dictionary<string, object> Call(string command)
    {
        var start = new ProcessStartInfo(Python, "-B -u \"" + Path.Combine(app, "controle_operador.py") + "\" " + command)
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = app
        };
        start.EnvironmentVariables["PYTHONUTF8"] = "1";
        using (var process = Process.Start(start))
        {
            var output = process.StandardOutput.ReadToEndAsync();
            var errors = process.StandardError.ReadToEndAsync();
            if (!process.WaitForExit(14000))
            {
                process.Kill();
                throw new IOException("A resposta do Estúdio demorou demais.");
            }
            if (process.ExitCode != 0)
                throw new IOException(errors.Result.Trim());
            return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(output.Result);
        }
    }

    async Task RefreshStatus()
    {
        if (refreshing || writing || IsDisposed) return;
        refreshing = true;
        long beganAt = viewEpoch;
        try
        {
            var data = await Task.Run(() => Call("status --liberar"));
            if (!IsDisposed && beganAt == viewEpoch) ShowStatus(data);
        }
        catch (Exception error)
        {
            if (!IsDisposed && beganAt == viewEpoch) {
                readable = false;
                operation.Text = "Consulta indisponível";
                operation.ForeColor = Alert;
                opDetail.Text = "Aguardando nova leitura do Estúdio";
                graphics.Text = "Medição desatualizada";
                graphics.ForeColor = Alert;
                graphicsDetail.Text = "";
                updated.Text = "Última leitura válida";
                ShowError(error);
            }
        }
        finally { refreshing = false; if (!IsDisposed) UpdateButtons(); }
    }

    async Task Change(bool pauseRequested)
    {
          if (!readable || writing || (pauseRequested && paused)) return;
        writing = true;
        viewEpoch++;
        UpdateButtons();
        try
        {
            var command = "controle " + (pauseRequested ? "pausar" : "retomar") + " painel " + revision;
            var result = await Task.Run(() => Call(command));
            if (IsDisposed) return;
            revision = Number(result, "revisao");
            paused = Flag(result, "pausado");
            operation.Text = paused ? "Pausa registrada" : "Retomada registrada";
            Message(paused ? "Pausa registrada. A operação em curso pode concluir." :
                "Retomada registrada. A fila pode receber novas operações.", Green);
        }
        catch (Exception error) { ShowError(error); }
        finally { writing = false; if (!IsDisposed) UpdateButtons(); }
        await RefreshStatus();
    }

    void ShowStatus(Dictionary<string, object> data)
    {
        readable = true;
        var control = Child(data, "controle");
        var gpu = Child(data, "gpu");
        var visual = Child(data, "visual");
        var counts = Child(data, "contagens");
        var worker = Child(data, "producao");
        revision = Number(control, "revisao");
        paused = Flag(control, "pausado");
        long running = Number(visual, "executando"), pending = Number(visual, "pendentes");
        bool reserve = Flag(gpu, "reserva_estudio");
        bool busy = reserve || running > 0 || pending > 0;
        operation.ForeColor = paused ? Gold : Green;
        bool visualAvailable = Meta(visual, "estado") == "disponivel";
        if (!visualAvailable) StartMotor();
        operation.Text = paused ? (busy ? "Pausando…" : "Pausado") :
            (running > 0 ? "Motor visual em uso" : (reserve ? "Recurso reservado" : pending > 0 ? "Fila visual aguardando" :
                (visualAvailable ? "Disponível" : "Aguarda o motor visual")));
        opDetail.Text = Number(data, "episodios") + " episódios\n" +
            (visualAvailable ? running + " renderizando · " + pending + " na fila do ComfyUI"
                : "Motor visual indisponível para consulta");
        var remote = Child(data, "projetos");
        if (!paused && worker != null)
        {
            operation.Text = Human(Meta(worker, "situacao_producao", Meta(worker, "estado")));
            if (Meta(worker, "situacao_producao").StartsWith("AGUARDA") ||
                !String.IsNullOrEmpty(Meta(worker, "alerta"))) operation.ForeColor = Gold;
            opDetail.Text = (Meta(worker, "episodio") + "  " + Meta(worker, "cena")).Trim() +
                "\n" + Meta(worker, "motivo", "Último sinal às " + Hour(Meta(worker, "ultimo_sinal")));
        }
        bool online = Recent(Meta(remote, "ultimo_ok"), 60) && String.IsNullOrEmpty(Meta(remote, "erro"));
        var desktop = Child(data, "desktop");
        bool desktopOnline = Flag(desktop, "ativo");
        connection.Text = online ? "Projetos Exempla sincronizados"
            : (desktopOnline ? "Desktop conectado" : "Aguardando sinais");
        connection.ForeColor = online || desktopOnline ? Green : Alert;
        string line = online ? "Projetos · última sincronização às " + Hour(Meta(remote, "ultimo_ok"))
            : Meta(remote, "erro", "Aguardando a sincronização dos projetos");
        string lastCall = Meta(desktop, "ultima_chamada");
        connectionDetail.Text = "Desktop · " + (desktopOnline ? "conectado" : "sem sinal") +
            (String.IsNullOrEmpty(lastCall) ? "" : " · chamada às " + Hour(lastCall)) + "\n" + line;
        graphics.Text = reserve ? "Reservada pelo Estúdio" : (running > 0 ? "Motor visual em uso" : "Sem reserva do Estúdio");
        graphics.ForeColor = busy ? Gold : Green;
        graphicsDetail.Text = Meta(gpu, "nome", "Medição NVIDIA indisponível") +
            (Number(gpu, "vram_total_mib") > 0 ? "\n" + Number(gpu, "vram_mib") + " / " + Number(gpu, "vram_total_mib") + " MiB · "
             + Number(gpu, "uso_percentual") + "% em uso" : "");
        var release = Child(control, "liberacao");
        if (paused && Flag(release, "confirmada"))
            Message("VRAM caiu de " + Number(release, "vram_antes_mib") + " para " +
                Number(release, "vram_atual_mib") + " MiB após a descarga.", Green);
        else if (paused && busy)
            Message("Pausa registrada. Aguardando a operação em curso e a fila visual.", Muted);
        else if (paused && !String.IsNullOrEmpty(Meta(release, "solicitada_em")))
            Message("Descarga solicitada ao ComfyUI. A medição ainda aguarda confirmação.", Muted);
        else if (paused && !visualAvailable)
            Message("Pausa registrada. O motor visual está sem sinal para conferir a descarga.", Muted);
        else if (paused && Meta(control, "estado_liberacao") == "execucao_nao_identificada")
            Message("Pausa registrada. A última execução do motor aguarda identificação como trabalho do Estúdio.", Muted);
        else if (paused)
            Message("Fila pausada e sem reserva do Estúdio. A medição acima mostra o uso total da placa.", Green);
        else if (worker != null && !String.IsNullOrEmpty(Meta(worker, "alerta")))
            Message(Meta(worker, "alerta"), Alert);
        else if (worker != null)
            Message(Meta(worker, "motivo", "Produção · " + Human(Meta(worker, "estado"))), Muted);
        else if (revision > 0)
            Message(online ? "Fila liberada. A retomada está disponível nos projetos." :
                "Fila liberada no Estúdio.", Green);
        long claimed = Number(counts, "REIVINDICADA") + Number(counts, "EM_EXECUCAO") +
            Number(counts, "EM_ANDAMENTO") + Number(counts, "EXECUTANDO");
        queueTitle.Text = "Fila de produção  ·  " + Number(counts, "PENDENTE") + " pendentes  ·  " +
            claimed + " atribuídas  ·  " + Number(counts, "CONCLUIDA") + " concluídas";
        var caixa = Child(data, "intercambio");
        long abertas = Number(caixa,"quantidade");
        if (caixa != null) {
            string canal = Human(Meta(caixa,"estado"));
            var espelhos = Child(caixa,"canais");
            var saida = Child(espelhos,"saida");
            if (Meta(saida,"estado")=="COMUNICACAO_PENDENTE") canal = Meta(saida,"erro","Comunicação pendente");
            var avisos = Child(caixa,"avisos_editoriais_ponte");
            bool ponteAtual = Recent(Meta(caixa,"ultimo_ok_ponte"),60);
            string assinatura = !ponteAtual ? "Ponte privada sem sinal atual" :
                (avisos == null ? "Ponte sem confirmação editorial" : Number(avisos,"assinaturas")+" conversas inscritas");
            if (ponteAtual && avisos != null && Number(avisos,"tentativas_esgotadas") > 0)
                assinatura += " · reenvios esgotados";
            else if (ponteAtual && avisos != null && Number(avisos,"aguardam_recebimento") > 0)
                assinatura += " · aguardando recibo do ChatGPT";
            connectionDetail.Text = "ChatGPT · " + canal + "\n" + assinatura;
            queueTitle.Text += "  ·  " + abertas + " pendências de comunicação";
        }
        string acao = Meta(worker,"acao_cabivel","Consultar a fila e o último sinal");
        string detalheOperacao = opDetail.Text + "\n" + acao + " · " + Hour(Meta(worker,"ultimo_sinal"));
        opDetail.Text = detalheOperacao;
        opDetail.AccessibleDescription = detalheOperacao;
        detalhesDoPainel.SetToolTip(opDetail,detalheOperacao);
        var canais = Child(data,"sinais_canais");
        if (canais != null) {
            var nomes = new [] { "Desktop", "Web", "Drive", "Consumidor" };
            string leitura = String.Join(" · ", nomes.Select(nome => {
                var sinal = Child(canais,nome.ToLowerInvariant());
                string idade = Meta(sinal,"idade_segundos");
                return nome + " " + Human(Meta(sinal,"estado","SEM_SINAL")) + (String.IsNullOrEmpty(idade) ? "" : " (" + idade + " s)");
            }));
            string detalhe = connectionDetail.Text + "\n" + leitura;
            connectionDetail.Text = leitura;
            connectionDetail.AccessibleDescription = detalhe;
            detalhesDoPainel.SetToolTip(connectionDetail,detalhe);
        }
        var rows = Get(data, "tarefas") as IEnumerable;
        var next = new List<string[]>();
        var episodios = Get(data,"episodios_da_fila") as IEnumerable;
        var ultima = Child(data,"ultima_persistencia");
        if (episodios != null) foreach(var obj in episodios) {
            var e = obj as Dictionary<string,object>;
            string id = Meta(e,"id");
            string persistida = Meta(ultima,"episodio")==id ? " · " + Meta(ultima,"arquivo") : "";
            next.Add(new[]{ id, Meta(e,"prioridade_na_ordem","—"), Human(Meta(e,"etapa_producao",Meta(e,"estado_editorial"))),
                Number(e,"candidatas") + "/" + Number(e,"cenas") + " candidatas" + persistida });
        }
        var pendencias = Get(caixa,"pendentes") as IEnumerable;
        if (pendencias != null)
            foreach(var obj in pendencias) {
                var p = obj as Dictionary<string,object>;
                next.Add(new[] {Meta(p,"episodio")+" "+Meta(p,"cena"),Meta(p,"responsavel"),Human(Meta(p,"etapa")),Human(Meta(p,"estado"))+" · "+Human(Meta(p,"marca"))});
            }
        if (rows != null)
        {
            foreach (var row in rows)
            {
                var item = row as Dictionary<string, object>;
                next.Add(new[] { Meta(item, "id"), Meta(item, "episodio"), Human(Meta(item, "tipo")), Human(Meta(item, "status")) });
            }
        }
        if (next.Count != queue.Rows.Count || next.Where((row, i) =>
            row.Where((value, col) => !Equals(value, queue.Rows[i].Cells[col].Value)).Any()).Any())
        {
            queue.Rows.Clear();
            foreach (var row in next) queue.Rows.Add(row);
            queue.ClearSelection();
        }
        updated.Text = "Atualizado às " + Hour(Meta(data, "atualizado_em"));
    }

    void UpdateButtons() { pause.Enabled = readable && !writing && !paused; resume.Enabled = readable && !writing; }
    void ShowError(Exception error) { Message(error.GetBaseException().Message, Alert); }
    void Message(string value, Color color) { feedback.Text = value; feedback.ForeColor = color; }
    static object Get(Dictionary<string, object> item, string key) { object value; return item != null && item.TryGetValue(key, out value) ? value : null; }
    static Dictionary<string, object> Child(Dictionary<string, object> item, string key) { return Get(item, key) as Dictionary<string, object>; }
    static bool Flag(Dictionary<string, object> item, string key) { return Equals(Get(item, key), true); }
    static long Number(Dictionary<string, object> item, string key) { long result; return Int64.TryParse(Meta(item, key), out result) ? result : 0; }
    static string Meta(Dictionary<string, object> item, string key, string fallback = "") { return Convert.ToString(Get(item, key) ?? fallback); }
    static bool Recent(string value, int seconds) {
        DateTimeOffset stamp;
        if (!DateTimeOffset.TryParse(value, out stamp)) return false;
        double age = (DateTimeOffset.UtcNow - stamp).TotalSeconds;
        return age >= 0 && age < seconds;
    }
    static string Hour(string value) { DateTimeOffset stamp; return DateTimeOffset.TryParse(value, out stamp) ? stamp.LocalDateTime.ToString("HH:mm:ss") : "—"; }
    static string Human(string value) {
        switch (value) {
            case "AGUARDA_APROVACAO_HUMANA": return "Aguarda sua aprovação";
            case "AGUARDA_REVISAO_EDITORIAL": return "Revisão editorial necessária";
            case "RECUPERANDO_AVALIACAO":
            case "RECUPERANDO_AUDITORIA": return "Recuperando avaliação";
            case "TRABALHO_DISPONIVEL": return "Trabalho disponível";
            case "AGUARDANDO_RECURSOS": return "Aguarda recurso técnico";
            case "AGUARDA_CHATGPT": return "Aguarda o ChatGPT";
            case "RESPOSTA_AGUARDANDO_APLICACAO": return "Resposta a aplicar";
            case "FALHA_OPERACIONAL": return "Falha operacional";
            case "TRABALHO_CONCLUIDO": return "Trabalho concluído";
            case "PRODUZINDO": return "Produzindo";
            case "REVISAO_EDITORIAL": return "Revisão editorial";
            case "PRODUCAO_AUDIOVISUAL": return "Produção audiovisual";
            case "ROTEIROS": return "Roteiros";
            case "CONCLUIDA": return "Concluída";
            case "PENDENTE": return "Pendente";
            case "EM_ANDAMENTO": return "Em andamento";
            case "EM_EXECUCAO": return "Em execução";
            case "REIVINDICADA": return "Atribuída";
            default: return value.Replace('_', ' ').ToLowerInvariant();
        }
    }
}
