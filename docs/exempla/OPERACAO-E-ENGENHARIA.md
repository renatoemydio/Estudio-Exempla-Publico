# Mapa de operação e engenharia do Estúdio Exempla

Documento de orientação e navegação, não nova norma editorial nem declaração de homologação. Base: documentação editorial v5.5, catálogo e código já publicados do Estúdio Exempla. A versão do software e a versão editorial são independentes.

## Separação de responsabilidades

| Camada | Autoridade e responsabilidade |
|---|---|
| Metodologia editorial | [Conjunto v5.5](v5.5/): identidade, pesquisa, roteiro, dossiê, produção visual, legendas e entrega. |
| Estúdio Windows | Coordenação da fila, estado e pausa, trabalho local, mídia, inventário e aplicação de decisões; estado atual deve ser obtido por consulta à instalação autorizada. |
| ChatGPT | Trabalho intelectual/editorial, interpretação das fontes, auditorias, apresentação de materiais e retorno identificado conforme as capacidades disponíveis e a ordem humana. |
| Ponte e canais | Transporte autorizado de materiais, demandas e retornos, sem substituir a autoridade do estado local. |
| Repositório público | Documentação, código saneado, catálogo de requisitos e laboratório de compilação/homologação. Não é fila nem banco operacional. |
| Engenharia oficial | Alterações e aceite do código oficial seguem o processo de engenharia do projeto; o laboratório público não substitui seu registro. |

## Processo editorial e audiovisual

O [Manual Operacional](v5.5/02_Manual-Operacional-de-Producao_v5.5.md) define os três modos e suas etapas. O [Padrões do Episódio](v5.5/03_Padroes-do-Episodio_v5.5.md) define o roteiro narrado e o dossiê executivos. Respeitar o modo selecionado, os portões humanos e a autoridade verbal do roteiro aprovado. TXT, ramo visual e ramo de áudio, aprovação visual, MP3 canônico, SRT definitivo, atualização dos tempos e convergência devem manter a identidade do episódio. A v5.5 não autoriza publicação no YouTube. O catálogo de software prevê capacidades adicionais, como áudio local conforme ordem, montagem e exportação autorizada; isso não é autorização automática nem alteração silenciosa da metodologia editorial.

## Requisitos do programa

O [catálogo público de requisitos](../requisitos.json) é a referência estruturada das 75 exigências da versão 1.0:

| Família | Conteúdo |
|---|---|
| OP | Operação do Windows, estado, fila, inventário, pausa, retomada e diagnóstico. |
| CM | Comunicação, materiais, identidade e versão das demandas, recebimento, apresentação, resposta, aplicação, contingência e canais. |
| ED | Seleção, pesquisa, roteiro, auditoria, checkpoints, dossiê e publicação. |
| AV | Preflight, ramos, decupagem, imagens, áudio, alinhamento, SRT, convergência, pacote e exportação autorizada. |
| HU | Decisões humanas vinculadas ao material e à revisão, escopo e histórico. |
| PS | Persistência, recuperação, consistência, concorrência, idempotência e rastreabilidade. |
| IN | Compilação, instalação, dependências, privacidade, atualização, retorno e aceite. |

## Código e documentação técnica publicada

- [Candidata do Estúdio 1.0](../../Exempla_Dev/Estudio_Exempla_1.0_20261126/): programa, integração, instalação e perfil de exemplo. O diretório Candidata contém componentes editoriais, fila, controle, geração e auditoria audiovisual, persistência e testes.
- [Ponte pública saneada](../../Exempla_Dev/Estudio_Exempla_1.0_20261126/Ponte/Fonte/): fonte de referência da comunicação e guia de conexão, sem provisionamento de credenciais reais.
- [Integração do motor visual](../../Exempla_Dev/Integracao_Motor_Visual_v1_20261106/): componentes de pipeline e montagem.
- [Núcleos históricos para testes](../../99_Teste_Estudio/): código disponível para homologação.
- [Instruções públicas do plugin de operação](../../plugins/operacao/skills/operar-estudio-exempla/SKILL.md): distinguir estado atual, demanda, apresentação, resposta e recibo de aplicação; consultar apenas ferramentas de operação autorizadas.
- [Receita, instalação e testes do laboratório](../../README.md).
- [Distribuição e hashes](../distribuicao.json), [homologação R6](../HOMOLOGACAO-WINDOWS-R6.json), [rotinas de homologação](../../tools/fase04/).

## Regras para trabalhar a partir do GitHub

Antes de uma mudança de engenharia, identificar a revisão, as exigências afetadas e os contratos do componente; preservar o trabalho existente e a separação entre programa e dados. Não substituir arquivos canônicos de episódio, registrar aprovação humana fictícia, executar produção ou mudar pausa sem ordem explícita. Demandas e retornos devem preservar identidade, revisão, material examinado e o resultado efetivamente aplicado. Não deduzir que uma ação foi aplicada apenas do transporte ou da apresentação. Se faltar acesso ao estado operacional, informar a limitação.

Usar somente fontes e dados apropriados à visibilidade pública. Credenciais, identificadores de acesso privado, bancos operacionais, filas, inventários reais, arquivos de episódios, configurações privadas, materiais pessoais e evidências não saneadas não pertencem ao repositório público. O conteúdo publicado do laboratório não constitui declaração de aceite integral da 1.0.

Para desenvolver ou revisar uma tarefa, partir do requisito e do código relacionado, registrar a versão, distinguir implementação de verificação e não anunciar resultados operacionais sem fonte atual.
