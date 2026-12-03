# Manual Operacional de Produção do Exempla

**Versão: 5.5**  
**Documento normativo central 2 de 3**

## 1. Função e autoridade

Este documento reúne o fluxo de produção, a decupagem e geração visual, os estados operacionais, a organização de pastas, o fechamento técnico e a análise de métricas.

Em matéria de etapas, modos de produção, densidade visual, geração e auditoria de imagens, arquivos, masters, ZIP, operação local do Work, estrutura de pastas e análise pós-publicação, este documento prevalece sobre formulações resumidas das demais fontes.

## 2. Definições operacionais

- **Direção narrativa:** primeira formulação apresentada ao usuário; não é o roteiro.
- **Roteiro narrado:** texto literário concebido para a voz, completo, compreensível na primeira escuta e diretamente utilizável no gerador de áudio.
- **Autoridade verbal:** roteiro narrado aprovado, que determina as palavras do áudio, do arquivo textual e do SRT.
- **Texto limpo de narração:** exportação em TXT do roteiro aprovado, sem título interno, Markdown, códigos, rubricas ou comentários.
- **Áudio de entrada:** MP3 ou WAV fornecido pelo usuário para conferência e canonização.
- **MP3 final canônico:** arquivo `EP000_Narracao_FINAL.mp3` efetivamente usado como autoridade temporal e referência do SRT.
- **SRT definitivo:** segmentação sincronizada do roteiro aprovado segundo o MP3 final canônico, depois de conferência verbal e alinhamento temporal.
- **Ramo visual:** dossiê, decupagem, Pacote de Geração Visual, geração, auditoria e aprovação das imagens.
- **Ramo de áudio:** entrega do texto limpo, geração externa pelo usuário, recebimento do áudio, canonização, conferência, alinhamento e produção do SRT.
- **Convergência:** reencontro obrigatório dos ramos depois da aprovação visual e da validação do MP3, antes da conclusão do pacote de produção.
- **Pacote de produção:** conjunto canônico de arquivos do episódio, independente da forma de entrega.
- **Entrega por ZIP:** forma normal de entrega dos modos assistido e direto quando o ChatGPT não opera diretamente na pasta local do episódio.
- **Entrega por pasta:** forma normal do modo semiautônomo, em que a pasta canônica no Drive é o próprio pacote entregue.
- **Dossiê de Produção:** projeto executivo e fonte canônica do episódio, construído sobre o roteiro aprovado e atualizado pelas alterações posteriores aprovadas.
- **Cálculo de referência visual:** intervalo preliminar obtido pela duração da narração dividida pela permanência preferencial de 2 a 3,5 segundos por imagem.
- **Decupagem visual:** análise integral do roteiro que define as imagens realmente necessárias e sua correspondência temporal com a narração.
- **Mapa de Montagem e Correspondência Audiovisual:** tabela cena a cena que liga trecho narrado, tempo, imagem, função dramática, prompt e continuidade.
- **Pacote de Geração Visual:** Ordem de Geração Visual Mestre e Prompts Executáveis por Lote Técnico.
- **Lote técnico:** unidade documental de continuidade que reúne um conjunto ordenado de cenas; no modo semiautônomo, sua execução pode ser atomizada em uma chamada por cena.
- **Imagem bruta:** saída inicial preservada para auditoria.
- **Imagem candidata:** saída que passou pela primeira triagem, mas ainda não foi promovida a asset aprovado.
- **Imagem aprovada:** imagem aceita narrativa, estética e tecnicamente para a sequência.
- **Master final:** versão PNG RGB 2160×3840 derivada da imagem aprovada e incluída no pacote de produção.
- **Contact sheet:** composição de conferência montada a partir dos masters aprovados; nunca substitui as imagens individuais.

## 3. Auditoria causal e dramática universal

Antes de avançar, toda história deve responder: situação inicial; personagem central; desejo ou tensão; motivação; obstáculo; ação; resistência; intensificação; gesto decisivo; consequência; virada; experiência humana revelada; frase final nascida da história.

Se o espectador precisar inventar um elo essencial, a história deve ser refeita.

No modo semiautônomo, o roteiro passa internamente por redação, auditoria adversarial, revisão e nova auditoria antes de ser apresentado ao usuário. O ciclo normal é limitado a três revisões completas. Persistindo dúvida documental ou narrativa substancial, o Work interrompe e apresenta o problema, em vez de aprovar a própria solução por conveniência.

## 4. Duração e densidade visual

Os episódios podem ter até 180 segundos. O alvo preferencial é de 75 a 150 segundos, com faixa recorrente entre 90 e 130.

Depois de estimada ou medida a duração da narração, calcular a faixa inicial de referência:

- duração ÷ 3,5 = piso preferencial presumido;
- duração ÷ 2 = limite superior de referência;
- arredondar resultados fracionários para cima.

O cálculo não decide a quantidade final. Ele serve para detectar propostas provavelmente subdimensionadas. Em seguida, analisar o roteiro integralmente e definir a quantidade definitiva conforme ações, reações, objetos, transições, passagens de tempo, consequências, reconhecimentos, viradas e necessidades de montagem.

Cada imagem deve permanecer preferencialmente entre 2 e 3,5 segundos. Permanência superior a 3,5 segundos exige função visual ou dramática reconhecível. Permanência superior a 5 segundos é excepcional e nunca pode resultar apenas da ausência de imagens suficientes.

Um mesmo período, parágrafo, bloco de áudio ou segmento de legenda pode exigir duas ou mais imagens. A cobertura deve alcançar toda a narração, do primeiro ao último segundo. O teto técnico é de 75 imagens.

## 5. Regra comum dos ramos

Depois da aprovação do roteiro, entregar imediatamente `EP000_Texto-da-Narracao.txt` e prosseguir com o ramo visual. A entrega do TXT não cria portão de espera pelo áudio.

Enquanto o ChatGPT ou o Work produz dossiê, decupagem, lotes, imagens e contact sheet, o usuário pode gerar o áudio externamente. O momento normal de entrega do áudio é a resposta do usuário à apresentação do contact sheet:

- `contact sheet aprovado; segue o áudio`; ou
- `contact sheet reprovado nas cenas indicadas; segue o áudio`.

O áudio também pode ser recebido antes. Nesse caso, deve ser preservado e registrado sem interromper a etapa visual ativa. O recebimento do áudio nunca equivale à aprovação visual e não exige novo envio depois das correções.

Nos modos assistido e direto, quando houver correções visuais após o recebimento do áudio, o processamento pode permanecer linear: concluir a correção visual e depois executar áudio, SRT e convergência. No modo semiautônomo, os dois ramos podem ser processados de forma intercalada, sem promessa de simultaneidade técnica literal. Em todos os modos, a convergência final exige contact sheet aprovado.

## 6. Modo assistido

### 6.1 Direção narrativa

Entregar ideia selecionada ou proposta; linha editorial; núcleo, quando aplicável; fonte; conflito humano; experiência principal; estilo provável; justificativa; risco narrativo; síntese da pesquisa quando obrigatória. O usuário aprova ou ajusta.

### 6.2 Roteiro narrado

Produzir o texto integral conforme o padrão verbal do projeto. Esta etapa é sempre autônoma e depende de aprovação explícita. Depois da aprovação, o roteiro torna-se a autoridade verbal do episódio.

Imediatamente após a aprovação:

1. registrar que alterações verbais posteriores exigirão recomposição das partes afetadas;
2. entregar `EP000_Texto-da-Narracao.txt`;
3. registrar o ramo de áudio como `TXT entregue; áudio externo em produção pelo usuário`;
4. prosseguir ao Dossiê de Produção segundo o portão normal do modo assistido, sem aguardar o áudio.

### 6.3 Dossiê de Produção

Incorporar integralmente o roteiro aprovado e desenvolver pesquisa, direção consolidada, auditoria causal, cálculo de referência visual, mapa de batidas, decupagem, personagens, objetos, parâmetros visuais, Mapa de Montagem, prompts específicos, edição, legendas e publicação.

Antes do MP3 final, os tempos do Mapa de Montagem são previstos. A quantidade de imagens deve registrar duração estimada, faixa matemática de referência, quantidade final definida pela análise do roteiro, justificativa de divergências e cenas longas.

O usuário aprova o dossiê. Ele se torna a fonte canônica viva do episódio e permanece ativo até o fechamento.

### 6.4 Pacote de Geração Visual

Extrair do dossiê a Ordem de Geração Visual Mestre e os Prompts Executáveis por Lote Técnico. Conferir total do dossiê, total da Ordem, soma dos lotes, cobertura integral e ausência de cenas fundidas ou lacunas.

### 6.5 Geração, auditoria e aprovação visual

O usuário executa os lotes no chat. O ChatGPT audita as saídas, solicita apenas regenerações necessárias e monta o contact sheet depois das imagens individuais existirem.

Ao apresentar o contact sheet, solicitar simultaneamente a aprovação visual e o áudio final caso ele ainda não tenha sido recebido. Se o usuário reprovar cenas e entregar o áudio, registrar o arquivo, concluir as correções visuais e depois seguir para a convergência sem solicitar novamente o áudio.

### 6.6 Convergência e entrega

Depois do contact sheet aprovado e do áudio recebido, canonizar o MP3, conferir contra o roteiro, alinhar, produzir o SRT, atualizar tempos reais, auditar a cobertura e criar o pacote de produção. A forma normal de entrega é ZIP único ou multipartes.

## 7. Modo direto

No modo direto, o ChatGPT executa sem aprovações editoriais intermediárias: seleção; pesquisa ou verificação; direção; roteiro; auditoria interna do roteiro; dossiê; Pacote de Geração Visual. Depois de consolidar o roteiro, entrega `EP000_Texto-da-Narracao.txt` e os Prompts Executáveis por Lote Técnico, sem aguardar o áudio.

O usuário executa os lotes e produz o áudio externamente durante essa fase. O ChatGPT audita todas as imagens, identifica cenas ausentes, trocadas, duplicadas ou inadequadas e solicita regeneração apenas do necessário. Quando a sequência estiver corrigida, apresenta o contact sheet final abreviado e solicita, na mesma ocasião, a aprovação visual e o áudio caso ainda não tenha sido recebido.

Se o contact sheet for reprovado e o áudio for entregue, o ChatGPT preserva o áudio, conclui a correção visual e depois executa conferência, SRT, atualização temporal e convergência. O pacote de produção somente é concluído quando áudio, SRT, dossiê e sequência visual coincidirem. A forma normal de entrega é ZIP único ou multipartes.

## 8. Modo semiautônomo em Work

### 8.1 Requisito de ambiente

O modo semiautônomo exige cumulativamente:

- aplicativo ChatGPT desktop;
- modo Work;
- pasta local aberta correspondente à raiz `Exempla`;
- estrutura principal reconhecida;
- versão canônica vigente localizada;
- permissão de leitura e gravação;
- área de trabalho do episódio disponível.

Se qualquer requisito faltar, interromper antes de criar o episódio. Informar a condição ausente e não converter silenciosamente o pedido em modo assistido ou direto.

### 8.2 Preflight obrigatório

Antes de produzir:

1. confirmar o caminho da raiz;
2. localizar a pasta documental mais recente que contenha os dez arquivos v5.5;
3. conferir leitura dos documentos 01, 02, 03, 04 e 10;
4. localizar códigos `EP000` em nomes de pastas e arquivos de `01_Episódios em Produção` e `02_Episódios Publicados`;
5. determinar o próximo código disponível sem confiar apenas na memória do chat;
6. testar gravação somente em `99_Entrada` ou na pasta recém-criada do episódio;
7. registrar o estado inicial.

Arquivos soltos em `01_Episódios em Produção` são permitidos. O Work não os reorganiza, move ou exclui. Eles podem ser considerados na detecção de códigos quando contiverem `EP000`.

### 8.3 Portões humanos

O modo possui dois portões humanos normais:

1. aprovação do roteiro narrado;
2. aprovação do contact sheet.

Interrupções adicionais só ocorrem por exceção: fonte essencial inacessível, controvérsia que altera a história, conflito externo de arquivos, divergência substancial entre áudio e roteiro, falha persistente da ferramenta ou impossibilidade de garantir integridade.

### 8.4 Depois da aprovação do roteiro

O Work:

1. salva o TXT na pasta de áudio;
2. registra que o usuário está produzindo externamente o áudio;
3. prossegue automaticamente com dossiê, decupagem, Ordem, lotes, geração, auditoria e regenerações;
4. não aguarda o MP3 antes de avançar no ramo visual.

O momento normal de recebimento do áudio é a resposta ao contact sheet. O arquivo pode ser anexado ao Work, colocado em `99_Entrada` ou depositado na pasta do episódio. O Work deve identificar a origem sem presumir que todo arquivo de áudio solto pertence ao episódio.

### 8.5 Produção visual autônoma

O lote técnico permanece como unidade documental de continuidade. A execução normal deve ocorrer cena por cena, em chamadas independentes, com salvamento e auditoria de cada saída antes da próxima. Essa atomização não altera a quantidade, a ordem nem o conteúdo do lote.

O Work mantém estados distintos: bruta, candidata, aprovada e master. Uma imagem não pode ser promovida por aderência parcial a requisito eliminatório.

### 8.6 Tratamento de falhas visuais

Classificar antes de repetir:

**Falha estrutural:** saída agrupada, quantidade errada, colagem, storyboard, cena ausente ou arquivo não individual. Procedimento: rejeitar; repetir uma vez com separação reforçada; dividir o lote; gerar apenas cenas faltantes.

**Falha semântica:** personagem, roupa, ação, objeto, ambiente ou época errados. Procedimento: regenerar individualmente; reformular uma vez; reunir pendências em Lote Técnico Extraordinário de Regeneração.

**Falha estética:** fotografia, live action, cartoon, anime, infantilização, impressionismo ilegível ou afastamento grave do realismo pictórico definido. Procedimento: reprovar como candidata; reforçar linguagem pictórica, materialidade de pintura e proibição de aparência fotográfica.

**Falha de ferramenta:** ausência de saída, erro de serviço, limite de uso ou repetição sem relação com o prompt. Procedimento: não degradar o prompt indefinidamente; registrar; preservar último prompt válido; interromper a sessão e permitir retomada.

Nenhuma estratégia idêntica deve ser repetida mais de duas vezes. Persistindo bloqueio, registrar pendência e pedir intervenção.

### 8.7 Persistência e retomada

Dentro de `99_Work/01_Controle`, manter pelo menos:

- `EP000_ESTADO-DO-EPISODIO.md`;
- `EP000_REGISTRO-DE-TENTATIVAS.md`;
- `EP000_MANIFESTO-DE-CENAS.csv`;
- `EP000_PENDENCIAS.md`.

Ao retomar, ler os arquivos existentes, conferir os assets salvos e continuar do último estado confirmado. Não reconstruir o episódio pela memória da conversa.

### 8.8 Concorrência com o usuário

O Work não possui exclusividade sobre a raiz. O usuário pode editar, mover ou criar arquivos simultaneamente.

- escrever normalmente apenas na pasta do episódio ativo, em seus temporários e em áreas expressamente autorizadas;
- antes de substituir arquivo canônico, verificar se ele foi modificado externamente;
- em caso de conflito, não sobrescrever e solicitar orientação;
- nunca alterar documentos canônicos, episódios anteriores, materiais de marca, arquivos soltos da raiz ou outros episódios sem ordem explícita;
- excluir automaticamente apenas temporários criados pelo próprio Work e inequivocamente substituídos.

### 8.9 Áudio, contact sheet e convergência

Ao apresentar o contact sheet, solicitar aprovação e áudio. Se o usuário entregar o áudio e reprovar cenas, o Work pode processar os ramos de forma intercalada: corrigir imagens, canonizar áudio, conferir roteiro e preparar alinhamento. Não declarar convergência final até o novo contact sheet ser aprovado.

### 8.10 Entrega

No modo semiautônomo, a pasta canônica do episódio é a entrega. O ZIP não é obrigatório e só é criado por solicitação expressa. A conclusão deve informar o caminho e declarar: `pacote de produção concluído e entregue`.

## 9. Estados operacionais

Usar, quando pertinente:

- `roteiro em auditoria interna`;
- `roteiro aguardando aprovação`;
- `TXT entregue; áudio externo em produção pelo usuário`;
- `ramo visual em produção`;
- `áudio recebido; preservado para processamento`;
- `correções visuais em produção`;
- `ramo visual concluído; aguardando áudio`;
- `episódio em convergência`;
- `pacote de produção concluído e entregue`;
- `pendência técnica registrada`.

Os estados não criam novos portões de aprovação.

## 10. Alterações e recomposição

### 10.1 Alterações verbais

Toda alteração relevante do roteiro depois da aprovação exige revisar TXT, áudio, SRT, duração, cálculo, batidas, cenas, tempos, prompts, publicação e dossiê. O áudio antigo não permanece final quando já não corresponde ao texto aprovado.

### 10.2 Alterações temporais

Mudança de voz, gerador, velocidade ou interpretação pode alterar a duração sem alterar as palavras. Nesse caso, preservar a autoridade verbal, refazer alinhamento e SRT, atualizar tempos e auditar a cobertura.

### 10.3 Correção visual localizada

Se a duração real produzir cenas longas ou lacunas, tentar primeiro redistribuir tempos entre imagens aprovadas sem violar causalidade. Solicitar novas imagens quando a redistribuição não resolver. Reapresentar contact sheet se a sequência for modificada.

### 10.4 Recomposição geral

Toda alteração aprovada vira nova unidade narrativa. Revisar organicamente as partes afetadas, sem absorver divergências silenciosamente.

## 11. Sistema visual

### 11.1 Princípio

> A imagem deve servir à narrativa.

O Exempla adota como base o realismo pictórico narrativo: ilustração adulta, modelagem realista, acabamento de pintura ou desenho refinado, leitura clara em tela vertical e atmosfera coerente com o drama.

### 11.2 Família 1 — Realismo pictórico contemporâneo

Composição organizada, desenho ou pintura digital refinada, luz controlada, expressões discretas e ambientes cotidianos. Indicada para dramas familiares, sociais e modernos.

### 11.3 Família 2 — Realismo pictórico histórico e contemplativo

Textura de pintura, luz atmosférica controlada, cores orgânicas, materialidade histórica e solenidade sem rigidez. Indicada para Escritura, santos, fábulas antigas, literatura, mitos e lendas.

### 11.4 Família 3 — Realismo pictórico sombrio ou graphic novel adulta

Contraste forte, sombras marcadas, paleta contida e composição dramática, sem aparência de quadrinhos infantis. Indicada para culpa, poder, perseguição, guerra, ambição, solidão e conflitos psicológicos graves.

### 11.5 Proibições gerais

Evitar:

- fotografia, aparência de live action ou frame de cinema;
- render ultrarrealista ou pseudo-fotografia de IA;
- cartoon, anime, caricatura ou traço infantil;
- estética de videogame genérica;
- impressionismo tão solto ou borrado que prejudique rosto, gesto, objeto ou continuidade;
- santinho genérico, brilho artificial constante e ícones decorativos sem função.

### 11.6 Critério de escolha

Escolher a variação que torne a ação inteligível e preserve a gravidade da história. A referência a mestres da pintura serve para qualidades visuais gerais — luz, composição, modelagem, cor e materialidade — e não para imitação literal de obra específica.

### 11.7 Continuidade

Conferir caracterização fixa, paleta, iluminação, época, arquitetura, objetos, roupas, progressão de desgaste, composição vertical e área segura. Coerência não autoriza repetição de assets para cenas diferentes.

## 12. Camadas da produção visual

1. cálculo de referência;
2. decupagem e Mapa de Montagem;
3. Ordem de Geração Visual Mestre;
4. Prompts Executáveis por Lote Técnico;
5. imagem bruta;
6. imagem candidata;
7. imagem aprovada;
8. master final;
9. contact sheet.

## 13. Mapa de Montagem

O dossiê registra, para cada cena: número; trecho narrado; início; fim; duração; ação visual; função dramática; personagens; objeto; movimento ou permanência; prompt; continuidade.

Antes do MP3 final, os tempos podem ser estimados. Depois da convergência, atualizar os tempos reais a partir do MP3 e do SRT definitivo. Qualquer limitação deve ser declarada no dossiê, no README e na auditoria.

O Mapa de Montagem é tabela executiva, não imagem, grid ou storyboard.

## 14. Ordem de Geração Visual Mestre e lotes

A Ordem contém somente episódio; quantidade de imagens; família visual; personagem fixo; ambiente; paleta; proibições; cenas; número; trecho narrado; duração prevista; função dramática; prompt específico.

Até 10 imagens, prompt executivo único é permitido. Mais de 10, dividir preferencialmente em lotes de 4 a 8 cenas. A soma dos lotes coincide com o dossiê e a Ordem.

No assistido e no direto, os lotes são entregues ao usuário para execução. No semiautônomo, o lote permanece registrado, mas a geração preferencial é atomizada cena por cena.

### 14.1 Cláusula fixa

> Gerar imagens finais separadas, uma por cena, em formato vertical 9:16, no estilo de realismo pictórico narrativo: claramente ilustradas, com modelagem realista e acabamento de pintura ou desenho refinado, sem aparência de fotografia, live action, render ultrarrealista, cartoon, anime ou caricatura. Sem texto legível, moldura, divisão interna, storyboard, grid, contact sheet ou colagem. Formato solicitado: PNG RGB, sem compressão com perda, adequado à normalização e ao master 2160×3840 px.

A solicitação de PNG e tamanho não dispensa auditoria. Saídas do gerador podem ter resolução inferior e devem ser tratadas como base intermediária até a normalização.

## 15. Elementos proibidos nos prompts

A Ordem e os prompts não contêm ZIP, manifesto, README, inventário, aprovação visual, contact sheet, storyboard, grid, infográfico, folha de produção ou mockup.

As imagens não contêm texto legível, moldura, divisão interna, storyboard, grid, contact sheet, colagem, infográfico, folha de produção ou mockup.

## 16. Auditoria visual e de cobertura

### 16.1 Requisitos eliminatórios

O descumprimento impede aprovação:

- imagem individual;
- ação central correta;
- personagem, roupa, ambiente, época e objeto essencial corretos;
- continuidade suficiente;
- composição vertical;
- realismo pictórico dentro da família escolhida;
- ausência de aparência fotográfica, live action, cartoon, anime ou infantilização;
- ausência de texto, grid, colagem e deformação grave;
- correspondência entre número, nome e prompt.

### 16.2 Requisitos de aperfeiçoamento

Podem admitir julgamento contextual: intensidade exata da luz, posição de objeto secundário, pequenas variações de textura, enquadramento alternativo e nuances de expressão que não eliminem a função dramática.

### 16.3 Auditoria da sequência

Conferir existência de todas as cenas, cobertura do primeiro ao último trecho, inexistência de lacunas, ausência de prolongamento por falta de asset e identidade numérica entre dossiê, Ordem, lotes e arquivos.

Imagem errada é descartada ou regenerada, nunca reaproveitada para outra cena.

### 16.4 Auditoria do arquivo persistido

Distinguir:

1. auditoria semântica da saída exibida pelo gerador;
2. auditoria técnica do arquivo salvo: integridade, nome, formato, modo de cor e dimensões;
3. auditoria da sequência persistida pelo contact sheet montado a partir dos masters salvos.

Se o visualizador local não conseguir reabrir um arquivo, declarar a limitação. Não afirmar auditoria visual completa do arquivo persistido apenas com base nos metadados.

## 17. Contact sheet

Montar somente depois dos masters individuais existirem. Nunca pedir ao gerador. O contact sheet deve usar os arquivos persistidos, numerar externamente as cenas e permitir ao usuário avaliar sequência, continuidade, duplicidade, função narrativa e lacunas.

A aprovação do contact sheet é sempre humana. Uma auditoria interna rigorosa não substitui esse portão.

## 18. Masters finais

Critérios mínimos:

- 2160×3840 px;
- proporção 9:16;
- PNG;
- RGB;
- nome correto;
- correspondência com a imagem aprovada;
- ausência de duplicidade não aprovada;
- qualidade visual suficiente depois da normalização.

As imagens podem ser geradas em resolução inferior e reamostradas. Nesse caso, registrar dimensões de origem e método de normalização. Não afirmar geração nativa em 2160×3840 quando ocorreu apenas redimensionamento.

PNG abaixo de 2 MB deve ser revisado; acima de 12 MB não é erro, mas deve ser observado em entregas por ZIP.

## 19. Estrutura principal do projeto

```text
Exempla/
├── 00_Documentos do Projeto/
├── 01_Episódios em Produção/
├── 02_Episódios Publicados/
├── 03_Banco de Idéias e Referências/
├── 04_Análise de Marketing/
└── 99_Entrada/
```

`01_Episódios em Produção` pode conter pastas de episódios e arquivos soltos usados pelo usuário. O Work não deve reorganizar essa área por iniciativa própria.

`02_Episódios Publicados` pode conter episódios já publicados ou agendados. O ChatGPT não publica, agenda nem move pastas automaticamente. A movimentação é feita pelo usuário ou mediante ordem explícita.

`00_Documentos do Projeto` pode preservar versões históricas. Para o modo semiautônomo, a versão canônica vigente é a pasta completa de maior número de versão validada pelo preflight; arquivos de versões diferentes não podem ser combinados.

## 20. Pasta do episódio

```text
EP000_Titulo-Curto/
├── 01_Dossie de Producao/
├── 02_Imagens/
│   ├── 01_Masters_2160x3840/
│   └── 02_Contact-Sheet/
├── 03_Audio/
├── 04_Legendas/
├── 05_Edicao/
├── 06_Publicacao/
├── 07_Final/
└── 99_Work/
```

`99_Work` é obrigatório apenas no modo semiautônomo e contém controle, lotes, brutas, regenerações, descartadas, auditorias e entradas temporárias. Ele não integra o inventário canônico do pacote.

### 20.1 Dossiê

`01_Dossie de Producao/EP000_Dossie-de-Producao_COMPLETO.md` é a fonte canônica do episódio. Conversões opcionais devem reproduzi-lo.

### 20.2 Áudio e legendas

`03_Audio` contém:

```text
EP000_Texto-da-Narracao.txt
EP000_Narracao_FINAL.mp3
```

O usuário pode entregar WAV ou MP3. A entrada é conferida e, quando necessário, convertida. O SRT é alinhado ao MP3 final canônico, não ao arquivo provisório.

`04_Legendas` contém `EP000_Legenda_FINAL.srt`.

### 20.3 Imagens

A estrutura canônica final contém apenas masters e contact sheet. Brutas, regenerações e descartadas permanecem em `99_Work` durante o modo semiautônomo e são excluídas do inventário final.

### 20.4 Edição

`05_Edicao` contém orientações para o Premiere e referencia os masters e o Mapa de Montagem; não duplica imagens.

### 20.5 Publicação

`06_Publicacao` contém os materiais textuais de apresentação no YouTube. O ChatGPT não realiza upload, agendamento ou publicação na v5.5.

### 20.6 Final

`07_Final` é área do usuário para MP4 e exportações temporárias do Premiere. Pode estar vazia no pacote de produção e nos episódios publicados. O MP4 não é componente obrigatório do manifesto ou inventário e pode ser removido pelo usuário depois da publicação.

### 20.7 Limpeza de `99_Work`

Ao concluir, o Work pode apagar temporários que ele próprio criou e que foram inequivocamente substituídos. Depois de solicitar exclusão, deve verificar o resultado. Se o Google Drive mantiver entrada residual visível, inacessível ou com `Acesso negado`, registrar `exclusão aceita; atualização local pendente`, não repetir compulsivamente e não ampliar a exclusão para pastas superiores.

Resíduo temporário claramente fora do conjunto canônico não bloqueia a conclusão, desde que conste na auditoria. O Work nunca altera automaticamente `C:\Users\<usuario>\.codex\generated_images` ou outras áreas técnicas externas à pasta Exempla.

## 21. Convenção de nomes

Arquivos de episódio começam por `EP000`. Usar nomes sem acentos quando isso melhorar compatibilidade:

- `EP000_Dossie-de-Producao_COMPLETO.md`;
- `EP000_Cena-01_Capa_MASTER-2160x3840.png`;
- `EP000_Texto-da-Narracao.txt`;
- `EP000_Narracao_FINAL.mp3`;
- `EP000_Legenda_FINAL.srt`;
- `EP000_Publicacao-YouTube.md`.

## 22. ZIP e forma de entrega

### 22.1 Assistido e direto

ZIP é obrigatório como forma normal de entrega quando o episódio é produzido sem acesso local à pasta canônica. O pacote deve ser dividido no menor número possível de partes, mirando até 150 MB por parte e nunca ultrapassando 180 MB por arquivo ZIP.

### 22.2 Semiautônomo

A pasta canônica é a entrega. Não criar ZIP automaticamente. Produzir ZIP somente mediante solicitação expressa, aplicando os mesmos limites.

Todo ZIP inclui o dossiê completo e definitivo. Nenhum resumo reduzido o substitui.

## 23. Controle de identidade do episódio

Antes de concluir, comparar roteiro no dossiê, TXT, MP3, SRT, duração e tempos reais, quantidade e ordem do Mapa, Ordem de Geração, lotes, masters, contact sheet, manifesto e inventário.

Nenhuma divergência pode ser absorvida silenciosamente.

## 24. Manifesto e inventário

Todo pacote de produção possui manifesto e inventário gerados a partir dos arquivos canônicos realmente presentes.

- em entregas por ZIP, descrevem o conteúdo dos ZIPs;
- no semiautônomo, descrevem a pasta canônica e excluem `99_Work`;
- não exigem MP4;
- não incluem arquivos soltos da raiz do projeto;
- registram limitações e resíduos temporários sem confundi-los com assets canônicos.

## 25. Análise de métricas

### 25.1 Momentos

24 horas; 7 dias; 30 dias; blocos de 5 ou 10 episódios.

### 25.2 Métricas principais

Visualizações; retenção média e curva; curtidas; comentários; compartilhamentos; inscritos; origem do tráfego; taxa de rejeição inicial quando disponível.

### 25.3 Registro por episódio

Código; título; data; linha; núcleo; fonte; experiências; estilo; duração; quantidade de imagens; média de segundos por imagem; cenas acima de 3,5 segundos; cenas acima de 5 segundos; métricas; observações; aprendizado; decisão.

### 25.4 Leitura qualitativa

- O público entendeu a cadeia causal?
- A história pareceu adulta ou infantilizada?
- A narração soou fluida, literária e clara?
- A frase final nasceu do drama?
- A decupagem cobriu a narração integralmente?
- O realismo pictórico serviu à história sem parecer fotografia ou cartoon?
- Houve cenas repetitivas ou tempo excessivo por falta de assets?
- Cenas longas possuíam função reconhecível?
- Um mesmo bloco verbal recebeu mais de uma imagem quando necessário?
- O dossiê final correspondeu ao documento desenvolvido durante a produção?
- Dossiê, roteiro, TXT, MP3, SRT e sequência visual permaneceram coerentes?
- A descrição identificou adequadamente a fonte?
- Título e capa promoveram a história sem clickbait?

### 25.5 Diagnóstico por queda

**Queda inicial:** capa, gancho, título, confusão, abstração, abertura oralmente pesada ou primeira imagem prolongada sem função.

**Queda no meio:** progressão fraca, repetição visual, narração lenta, frases telegráficas, períodos difíceis, explicação excessiva, densidade insuficiente ou cenas tentando representar ações demais.

**Queda final:** consequência ou virada mal coberta, permanência prolongada por falta de assets, fechamento visual genérico ou divergência entre narração e imagem.

### 25.6 Auditoria quantitativa

Registrar duração total do MP3; faixa de referência; quantidade final; média real; distribuição das durações; cenas longas; trechos com repetição ou cobertura insuficiente; divergências entre dossiê, SRT e edição. Registrar blocos de legenda acima dos limites, velocidade de leitura e correções manuais relevantes.

### 25.7 Comparação e decisões

Comparar as cinco linhas e, nas Narrativas Católicas, os três núcleos. Decisões estruturais exigem padrões repetidos, não um vídeo isolado.

## 26. Limitações técnicas

Declarar limitações antes de etapas longas e registrar as que afetarem a entrega.

Nunca declarar pacote de produção concluído quando dossiê, inventário, TXT, MP3, SRT, masters, sequência aprovada e demais entregáveis não coincidirem. A incapacidade de processar áudio bloqueia o SRT definitivo; a incapacidade de reabrir arquivos visuais bloqueia a declaração de auditoria visual completa do arquivo persistido, mas não impede a apresentação do contact sheet ao usuário com a limitação explicitada.

## 27. Regra final

> Modo assistido significa aprovações sucessivas. Modo direto significa produção sem aprovações editoriais intermediárias. Modo semiautônomo significa execução local persistente com dois portões humanos normais. Nenhum modo significa ausência de decupagem, auditoria, áudio final, SRT ou integridade documental.
