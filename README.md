# Estúdio Exempla · R6 pública

Este repositório é o laboratório auxiliar de compilação e testes. O código oficial, as correções e a matriz de aceite da versão 1.0 são mantidos no repositório privado. A equipe registra ali a origem de cada arquivo exportado e confronta os hashes antes de aproveitar um resultado público. As versões R6 desta página identificam os componentes saneados que podem ser recompilados publicamente.

O workflow manual desta branch usa somente os ativos da pré-release pública identificada em `docs/distribuicao.json`. O pacote, o manifesto e os resultados têm hashes próprios. O teste usa duas identidades sintéticas e desliga apenas os convidados Hyper-V do executor descartável. Achados de regressão voltam à engenharia privada com a execução, o componente afetado e o resultado da contraprova.

Esta edição permite compilar e testar em Windows o coordenador do Estúdio, os núcleos Go, o iniciador, o painel, os trabalhadores e a ponte. A distribuição abre com uma fila de homologação pausada. Os 75 requisitos da versão 1.0 estão em [docs/requisitos.json](docs/requisitos.json).

## Instalar em Windows

1. Baixe o ZIP da candidata e o manifesto da [pré-release](https://github.com/renatoemydio/Estudio-Exempla-Publico/releases). Confira o SHA-256 com `Get-FileHash` e compare com `docs/distribuicao.json` na revisão do ensaio.
2. Extraia o ZIP para uma pasta nova. Com Python 3.10 de 64 bits, execute na raiz extraída `py -3.10 -B instalacao.py instalar --raiz C:\Lab\Perfil`. A primeira instalação exige uma pasta vazia ou nova. Cada instalação tem seu próprio estado, histórico e fila.
3. Execute `py -3.10 -B instalacao.py verificar --raiz C:\Lab\Perfil` e `py -3.10 -B instalacao.py diagnosticar --raiz C:\Lab\Perfil`. O atalho `Abrir_Estudio_Exempla.cmd` fica na raiz do perfil instalado.

O perfil de exemplo descreve os recursos de imagem, montagem e transcrição. Para usar voz própria autorizada, indique os caminhos em `workers_qwen.exemplo.json`, o nome de exibição da voz e o SHA-256 do arquivo de embedding. Também é possível definir `EXEMPLA_QWEN_HOME`, `EXEMPLA_QWEN_DADOS`, `EXEMPLA_QWEN_EMBEDDING`, `EXEMPLA_QWEN_EMBEDDING_SHA256` e `EXEMPLA_QWEN_VOZ`. Modelos e embeddings são fornecidos pelo operador. Os exemplos de Drive e da ponte precisam de configuração específica do perfil que será utilizado.

## Reproduzir a compilação

Use um clone Git no Windows x64, Python 3.10, Go 1.23.2, PowerShell 7 com Roslyn e as bibliotecas de referência do .NET Framework. A partir da raiz do clone, execute `py -3.10 -B tools/fase04/compor.py C:\Lab\Build-A --go C:\Go\bin\go.exe`. Repita com outro diretório novo. O manifesto identifica o commit dos fontes e os compiladores. Os hashes dos dois ZIPs devem coincidir com a mesma cadeia.

## Testar a candidata

O workflow [Homologação Windows R6](https://github.com/renatoemydio/Estudio-Exempla-Publico/actions/workflows/homologacao-windows.yml) obtém o pacote público e confere os hashes do ZIP e do manifesto. O ensaio IN-04 verifica a proteção de uma credencial sintética entre duas identidades Windows. O ensaio PS-03 desliga e religa um convidado em pausa, interrompe uma aplicação em andamento, reabre pelo iniciador e verifica a fila, a revisão, o recibo e a aplicação única. O teste roda com volume persistente e com disco de sistema. Os resultados de cada execução ficam nos artefatos do Actions.

Para testar grupos funcionais em perfis temporários, execute `py -3.10 -B tools/fase04/homologar.py C:\Lab\Distribuicao C:\Lab\Evidencias caixa decisoes estado materiais`. Cada grupo cria materiais e decisões sintéticos em sua própria instalação.

[Resultados da revisão 2 e hashes dos artefatos de prova](docs/HOMOLOGACAO-WINDOWS-R6.json). O teste do disco de sistema reproduziu uma falha na primeira edição pública. A revisão 2 passou nas duas variantes de armazenamento e na proteção de credenciais entre contas Windows.

A R6 pública tem histórico e hashes de compilação próprios. O aceite da versão 1.0 exige homologação integral.

## Documentação editorial e operacional do Exempla

A [base documental do Exempla](docs/exempla/README.md) reúne as dez fontes integrais v5.5 do Projeto ChatGPT, com índice, hierarquia de fontes e orientação para consulta por outros chats. Para começar uma conversa fora do Projeto, use [Iniciar um chat](docs/exempla/INICIAR-CHAT.md). Para relacionar a metodologia aos requisitos e componentes do programa, consulte o [Mapa de operação e engenharia](docs/exempla/OPERACAO-E-ENGENHARIA.md). Esta publicação documental não altera a condição de laboratório auxiliar do repositório nem o estado operacional da instalação.
