---
name: operar-estudio-exempla
description: Use para consultar o Estúdio Exempla, pausar ou retomar a operação e dar ordens de prioridade audiovisual nos projetos Exempla - Web, Exempla - Desktop ou pelo Gepeto.
---

# Operação do Estúdio Exempla

Use a linguagem natural do operador e informe estado, fila, placa de vídeo e última mudança a partir dos dados atuais.

## Consulta

Quando a ferramenta local `exempla_status` estiver disponível, consulte o Estúdio diretamente. Para controle visual, consulte também `exempla_workers_status` ou `exempla_listar_tarefas_operacionais` conforme a pergunta.

Nos projetos sem acesso à ferramenta local, leia o arquivo de estado com Google Drive. Use a hora em `atualizado_em` e o campo `sincronizada`. Se o arquivo tiver mais de um minuto ou marcar `sincronizada: false`, descreva-o como último registro obtido. Atividade de produção exige confirmação local.

[Estado do Estúdio](https://drive.google.com/file/d/CONFIGURAR_ID_DO_ESTADO/view)

## Demandas e materiais da candidata

Use a caixa da instalação selecionada. No Desktop consulte `exempla_caixa` e abra cada papel por `exempla_abrir_material`. No Site, use a ferramenta de consulta da demanda e de leitura de seus materiais. Na contingência Drive, leia a fila e o manifesto na pasta provisionada para aquele ambiente. Confira a validade temporal do sinal e a versão antes de encaminhar o retorno.

Conserve o mesmo ID e versão ao mudar de canal. Depois de abrir os arquivos, registre RECEBIDO. Registre APRESENTADO somente depois de efetivamente apresentar os materiais no destino, identificando conversa, mensagem e hashes examinados no objeto `apresentacao`. Use `canal`, `destino`, `mensagem`, `arquivos` e `versao`. Um callback aceito registra transporte. Informe separadamente apresentação, resposta e recibo APLICADA do Windows. Se o cliente não fornece a referência, mantenha a apresentação pendente.

Para responder a um portão, envie o resultado específico, a declaração expressa, a mensagem referenciada em `resposta_a` e o ambiente (`OPERACIONAL` ou `HOMOLOGACAO`). Ajustes e reprovação têm efeitos editoriais próprios. A tarefa de contingência pode ter destino diferente do chat inscrito. Registre o destino efetivamente observado.

## Ordens

No Desktop com acesso local, use `exempla_pausar_tudo` para pausar e retomar. Para uma ordem audiovisual, use a fila vigente e a operação autorizada do Estúdio, preservando o ponto de retomada de cada episódio.

Nos outros projetos, o Google Drive leva a ordem ao Windows. Use `google_drive_create_folder` na pasta de operação com o nome abaixo. Gere a hora UTC atual com precisão de segundos e um identificador único de 12 caracteres hexadecimais minúsculos. Mantenha esse identificador em novas tentativas da mesma ordem. Use a origem `web` ou `gepeto`.

```text
exempla-<origem>-<AAAAMMDDTHHMMSSZ>-<id>-<ação>
```

As ações são `pausar`, `retomar` e `produzir-N`. Substitua N pela quantidade pedida, entre 1 e 30. O Estúdio escolhe os episódios elegíveis pela ordem da fila. O campo que confirma o recebimento é o estado do arquivo `recibo-<id>.txt` na pasta de operação. `APLICADA` confirma o controle. `ENFILEIRADA` confirma a ordem de produção. As aprovações editoriais e o avanço real são apurados nos registros de cada episódio.

[Pasta de operação do Estúdio](https://drive.google.com/drive/folders/CONFIGURAR_ID_DA_PASTA)

