# Controle da Versão — Exempla v5.5

**Documento administrativo — não é fonte ativa obrigatória**

## 1. Mudança central

A versão 5.5 preserva a identidade editorial, as cinco linhas, o padrão de roteiro, a densidade visual, a autoridade verbal do roteiro e a autoridade temporal do MP3, mas cria o **Modo Semiautônomo em Work** e consolida regras que antes dependiam do contexto acumulado do Projeto.

A versão também adota como padrão estético preferencial o **realismo pictórico narrativo**, distingue conteúdo do pacote e forma de entrega, corrige a arquitetura das pastas principais e torna explícito o momento normal de recebimento do áudio.

## 2. Três modos

- **Assistido:** aprovações sucessivas; TXT entregue depois do roteiro; ramo visual prossegue sem esperar áudio; áudio normalmente recebido na resposta ao contact sheet; entrega por ZIP.
- **Direto:** produção automática até os lotes; TXT entregue; usuário executa lotes e áudio externamente; áudio normalmente recebido na resposta ao contact sheet; entrega por ZIP.
- **Semiautônomo:** exclusivo do desktop em Work com a raiz `Exempla` aberta; dois portões humanos normais; geração e auditoria local persistente; entrega pela pasta canônica; ZIP opcional.

## 3. Regra comum do áudio

A entrega do TXT não cria espera. O ChatGPT prossegue no ramo visual enquanto o usuário gera o áudio. O momento normal de entrega é a resposta à apresentação do contact sheet, com aprovação ou reprovação visual. Áudio recebido com contact sheet reprovado permanece válido e não precisa ser reenviado.

O usuário pode fornecer MP3 ou WAV, mas o arquivo temporal canônico do pacote é `EP000_Narracao_FINAL.mp3`. O SRT definitivo deriva desse arquivo.

## 4. Modo semiautônomo e segurança local

O modo exige preflight, leitura da versão documental vigente, determinação do código do episódio pelos arquivos existentes, registro de estado, execução visual cena por cena, escalonamento de falhas, retomada por arquivos persistidos e escrita limitada ao episódio ativo e a áreas autorizadas.

Arquivos soltos em `01_Episódios em Produção` são permitidos. O Work não os reorganiza. O usuário pode atuar simultaneamente na raiz; conflitos externos bloqueiam sobrescrita automática.

Exclusões temporárias são verificadas. Entrada residual do Google Drive que permaneça visível e inacessível é registrada como latência de sincronização, sem repetição compulsiva.

## 5. Sistema visual

O padrão passa a ser realismo pictórico narrativo: pintura ou desenho refinado, modelagem realista, maturidade e clareza, sem aparência de fotografia ou live action. Permanecem proibidos cartoon, anime, caricatura, infantilização, pseudo-fotografia de IA e impressionismo que prejudique legibilidade.

O processo distingue imagem bruta, candidata, aprovada e master. No semiautônomo, lotes continuam como unidades documentais, mas a execução preferencial é cena por cena. Masters podem resultar de normalização; dimensões de origem devem ser registradas.

## 6. Pacote de produção e ZIP

O estado comum é `pacote de produção concluído e entregue`.

- Assistido e direto: ZIP obrigatório como forma normal de entrega, no menor número de partes, até 180 MB por ZIP.
- Semiautônomo: pasta canônica é a entrega; ZIP somente mediante solicitação.

O MP4 não integra o pacote obrigatório. `07_Final` é área do usuário. O ChatGPT não publica nem agenda no YouTube e não move episódios para Publicados sem ordem explícita.

## 7. Estrutura principal

```text
Exempla/
├── 00_Documentos do Projeto/
├── 01_Episódios em Produção/
├── 02_Episódios Publicados/
├── 03_Banco de Idéias e Referências/
├── 04_Análise de Marketing/
└── 99_Entrada/
```

A pasta intermediária `Episódios Finalizados` deixa de existir. `Episódios Publicados` pode conter vídeos agendados ou publicados.

## 8. Arquivos alterados substancialmente

- `01_Fundamentos-e-Identidade-do-Exempla_v5.5.md`;
- `02_Manual-Operacional-de-Producao_v5.5.md`;
- `03_Padroes-do-Episodio_v5.5.md`;
- `04_Instrucoes-do-Projeto-no-ChatGPT_v5.5.md`;
- este documento 10.

## 9. Bancos de ideias

Os bancos 05, 06, 08 e 09 foram republicados com nova versão e referências internas atualizadas. Cabeçalhos redundantes de volume foram uniformizados nos arquivos 08 e 09.

O arquivo 07 recebeu uma correção editorial: a entrada duplicada do mito de Midas foi retirada da linha literária, permanecendo no Banco de Outras Matrizes, e substituída por uma matriz de *A Morte de Ivan Ilitch*, de Liev Tolstói.

## 10. Arquitetura documental

A arquitetura permanece com dez arquivos canônicos:

- três documentos normativos centrais;
- cinco bancos de ideias;
- um documento de configuração do ChatGPT;
- um controle administrativo da versão.

Somente oito arquivos precisam ser fontes ativas: 01, 02, 03 e 05 a 09. O arquivo 04 serve ao campo de instruções. O arquivo 10 serve ao arquivamento e à auditoria.

## 11. Arquivos canônicos

- `01_Fundamentos-e-Identidade-do-Exempla_v5.5.md`
- `02_Manual-Operacional-de-Producao_v5.5.md`
- `03_Padroes-do-Episodio_v5.5.md`
- `04_Instrucoes-do-Projeto-no-ChatGPT_v5.5.md`
- `05_Banco-de-Ideias_Fabulas-Modernas-Originais_Vol-01_v5.5.md`
- `06_Banco-de-Ideias_Fabulas-Classicas-Adaptaveis_Vol-01_v5.5.md`
- `07_Banco-de-Ideias_Matrizes-Literarias-Classicas_Vol-01_v5.5.md`
- `08_Banco-de-Ideias_Narrativas-Catolicas_Vol-01_v5.5.md`
- `09_Banco-de-Ideias_Outras-Matrizes-Narrativas_Vol-01_v5.5.md`
- `10_Controle-da-Versao_v5.5.md`

## 12. Regra de substituição

A v5.4 deve ser arquivada como histórica e retirada das fontes ativas. A v5.5 deve ser incorporada como conjunto integral, sem mistura normativa entre versões.

Atualizar o campo de instruções com a Parte I do arquivo 04. Carregar como fontes ativas somente os oito arquivos definidos na seção 10.

## 13. Inventário dos arquivos não autorreferenciais

| Arquivo | Tamanho em bytes | SHA-256 |
|---|---:|---|
| `01_Fundamentos-e-Identidade-do-Exempla_v5.5.md` | 16415 | `808f5445257664c8394b911901aa570d524344613421fbb3f584b0f7fb9f1a25` |
| `02_Manual-Operacional-de-Producao_v5.5.md` | 33583 | `8720ff5c47583954fb3ce5f2b2dfa91c3bd6c5a2fc7fabd43f2273fefa54c0fa` |
| `03_Padroes-do-Episodio_v5.5.md` | 32390 | `88ee29c5876d5319cf89a780f6f2be941c0f3643e49173225dac8af13a19e7dd` |
| `04_Instrucoes-do-Projeto-no-ChatGPT_v5.5.md` | 8675 | `5269b63680f5337d927897c0d8d3dc4cbc6f57889caf93c441e4ff1ed04d3502` |
| `05_Banco-de-Ideias_Fabulas-Modernas-Originais_Vol-01_v5.5.md` | 16422 | `b6bbb868d2a0770edc9ad8ab165dcfd656dc3b7368e43f09edf2c53e26508e09` |
| `06_Banco-de-Ideias_Fabulas-Classicas-Adaptaveis_Vol-01_v5.5.md` | 15232 | `792b49d992d83ec5b066aa064f3a2881c00403f8a9286e65d21fe6b8dc5f4d26` |
| `07_Banco-de-Ideias_Matrizes-Literarias-Classicas_Vol-01_v5.5.md` | 16416 | `5eea0d249b7f411d20d7c608acd7589f959276597bd4dad030647ae351b567aa` |
| `08_Banco-de-Ideias_Narrativas-Catolicas_Vol-01_v5.5.md` | 18783 | `5e464bd220227ae3d8685f2f7d72246bda82bcb42f28f617d679176ed2bae4ef` |
| `09_Banco-de-Ideias_Outras-Matrizes-Narrativas_Vol-01_v5.5.md` | 17106 | `c567e4ab66fcb76c634b63313993d534e755f6b0ed6291d4842751e25abab7f5` |

O hash deste próprio documento não é inscrito nele para evitar autorreferência. O hash do ZIP é informado externamente.

## 14. Conferência estrutural

O diretório e o ZIP devem conter exatamente dez arquivos Markdown. A auditoria deve confirmar:

- todos identificados como v5.5;
- ausência de referências normativas residuais a v5.4;
- presença explícita dos três modos;
- entrega do TXT sem espera pelo áudio;
- recebimento normal do áudio com a resposta ao contact sheet;
- ZIP obrigatório apenas no assistido e direto;
- pasta canônica como entrega semiautônoma;
- MP4 fora do pacote obrigatório;
- ausência de `Episódios Finalizados` na estrutura vigente;
- presença do realismo pictórico narrativo;
- ausência de autorização para publicação automática no YouTube;
- presença obrigatória de TXT, MP3 e SRT no pacote concluído;
- coerência entre instruções curtas e documentos ampliados.

## 15. Regra final

> O roteiro determina o que é dito. O áudio determina quando é dito. A imagem revela o drama. A documentação preserva a identidade entre os três e o modo de produção determina apenas como o pacote é executado e entregue.
