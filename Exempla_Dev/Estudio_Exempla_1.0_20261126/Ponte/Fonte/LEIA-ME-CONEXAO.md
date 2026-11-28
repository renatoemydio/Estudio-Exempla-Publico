# Conexão privada do Estúdio

Abra `Abrir_Estudio_Exempla.cmd na raiz do perfil` para acompanhar a operação
no Windows. O painel mostra a fila de produção, o estado do gerador, a memória
da placa e os sinais do conector Desktop e da ponte privada.

O atalho também aciona a conexão privada. A conexão usa a credencial existente
e o Node registrado pelo Estúdio; a trava local impede agentes duplicados.
Cada abertura recebe novos arquivos de log, preservando os anteriores.
Conectar não retoma a produção nem aprova um portão.

Desde a reconexão de 26/11/2026, a pausa principal publicada representa a
instalação operacional 0.57. Os indicadores da candidata v2.1 ficam separados.
O sinal de acompanhamento consulta o estado sem solicitar descarga da GPU e
preserva inventários e revisões anteriores. A preservação física não reabre
acesso a cópias vencidas; os prazos de consulta continuam valendo.

## O que a conexão foi preparada para fazer

- Consultar a operação atual, a candidata v2.1 e o último inventário.
- Pausar e retomar a fila de produção pela revisão exibida no painel. A pausa
  bloqueia novos trabalhos. Uma operação que já usa a placa pode terminar.
  Com a fila visual vazia, o Estúdio solicita a descarga dos modelos quando
  identifica a última execução como sua. O painel mostra a medição da memória
  e informa quando a descarga está aguardando confirmação.
- Solicitar os arquivos de um portão que esteja pronto para decisão. A pessoa
  deve abrir a revisão privada, examinar o material, escrever sua declaração e
  clicar para aprovar ou rejeitar. Uma chamada do chat, sozinha, não decide o
  portão. O computador confere novamente os hashes antes de registrar a decisão.
- Consultar o resultado de cada solicitação pelo identificador retornado.
- Receber uma ordem para inventariar, em modo somente leitura, as pastas
  `01_Episódios em Produção` e `02_Episódios Publicados`. O resultado lista
  episódios, arquivos, materiais encontrados e itens a conferir. Os registros
  documentais são apresentados como evidências, sem transformar sua existência
  em uma aprovação ou em comprovação de publicação.

O Gate 2 vincula áudio, prancha e masters conforme o snapshot do Estúdio.
Legendas SRT e mapa de montagem não são incluídos automaticamente. A revisão
humana deve indicar seu alcance verdadeiro.

## Dados e acesso

A área criada é privada para o dono da conta. A ponte transmite o estado
resumido do Estúdio; arquivos do portão só seriam copiados para armazenamento
privado quando uma revisão é solicitada. O acesso à cópia expira em 24
horas. A conexão atual preserva as cópias vencidas; uma futura limpeza deve ser
tratada separadamente, mantendo os registros das decisões.
Quando o inventário é solicitado, os nomes, tamanhos e datas dos arquivos e
trechos breves de registros relevantes são enviados à mesma área privada para
permitir a consulta no ChatGPT. O acesso ao inventário também expira em 24
horas; uma reconexão não exclui a cópia anterior.

O computador inicia apenas conexões de saída para o serviço privado; nenhuma
porta local é aberta pela ponte. A credencial do agente está protegida pelo
Windows para o usuário atual e mantida fora do código. O computador precisa
ficar ligado e acordado para responder. O conector foi verificado como privado
e a consulta pelo Android retornou o estado da fila de simulação.

## Usar no ChatGPT

Use o aplicativo **Estúdio Exempla — Controle privado** para consultar o
Estúdio, pedir inventário ou preparar uma revisão. Confirme que o computador
está conectado e que a revisão do controle é atual antes de pausar ou retomar.
Para decidir um portão, abra a revisão, examine os arquivos e confirme sua
decisão expressa.

Com a atualização do servidor publicada, uma conversa no ChatGPT Web em modo
Work ou no Gepeto pode se inscrever no evento `estudio.retomado`. Quando o
operador retoma pelo painel, a ponte envia a revisão e a origem da retomada
às conversas que já estavam inscritas. O aceite pelo ChatGPT aparece no painel.
A própria conversa confere o estado atual e a autorização antes de continuar.

Para verificar a instalação, consulte a versão e o último sinal no painel.
A publicação anterior aceita consultas enquanto a ponte estiver ligada.
O controle global pelo aplicativo Web e o evento de retomada exigem a
publicação do servidor atualizado.

## Ensaios

`node --test testes/ponte-local.test.mjs` exercita o painel Web, o controle
por revisão, as inscrições e novas tentativas de aviso, os recibos e as
operações de inventário e revisão em simulação. O teste confere a integridade
do estado de um episódio real antes e depois do ensaio.

`npm run build` prepara o servidor, o manifesto de hospedagem e as migrações.
O código do agente fica na pasta `agente`.
