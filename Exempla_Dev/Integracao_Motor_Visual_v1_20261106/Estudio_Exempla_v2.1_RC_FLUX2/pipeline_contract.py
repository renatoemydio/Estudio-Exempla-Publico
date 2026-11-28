"""Closed literals recovered from Core v0.30; artifact types/status remain open."""
STATES = (
    'ROTEIRO_EM_DESENVOLVIMENTO', 'ROTEIRO_AGUARDANDO_RENATO',
    'ROTEIRO_APROVADO', 'AUDIO_CANDIDATO', 'DECUPAGEM_CONSOLIDADA',
    'VISUAL_EM_PRODUCAO', 'AUDITORIA_VISUAL_CHATGPT',
    'AGUARDANDO_APROVACAO_AV', 'CONVERGENCIA_FINAL', 'FINALIZADO',
)
GATES = ('SCRIPT_APPROVAL', 'AUDIOVISUAL_APPROVAL')
AUDIT_ORIGINS = ('ChatGPT', 'LOCAL')
AUDIT_RESULTS = ('APROVADA', 'REPROVADA')
APPROVAL_RESULTS = ('APROVADO', 'REJEITADO')
STEP_STATES = ('PENDENTE', 'EXECUTANDO', 'CONCLUIDA', 'FALHOU', 'BLOQUEADA',
               'AGUARDANDO_GATE', 'IGNORADA_POR_DEPENDENCIA')
ISSUE_CLASSES = ('BLOQUEIO_GLOBAL', 'BLOQUEIO_DE_RAMO', 'BLOQUEIO_SEQUENCIAL',
                 'ERRO_NAO_BLOQUEANTE')
ISSUE_STATES = ('ABERTA', 'CORRIGIDA', 'ACEITA_COMO_LIMITACAO', 'BLOQUEANTE',
                'AGUARDANDO_HUMANO')
EVIDENCE = {
    'core_sha256': 'cbfaa73373f6cd394e6f2415b91dac1e83d29cbe3f19cce25673d2aa4c380d9b',
    'source': 'Teste_Integrado_EP_TESTE_030/Relatorios/FASE2_CORE_ESTATICA.txt',
    'states': 'main.map.init.0 0x4ec280..0x4ec440',
    'gates': 'main.registerApproval 0x4f0780..0x4f0808',
    'audit': 'main.registerAudit 0x4efe25..0x4eff04',
    'approval': 'main.registerApproval 0x4f0866..0x4f089b',
    'artifacts': 'main.registerArtifact: nonempty strings, not closed enums',
}


def patch_schemas(tools):
    rules = {
        'exempla_registrar_auditoria': {
            'origem': (AUDIT_ORIGINS, 'ChatGPT é auditoria canônica; LOCAL é controle local.'),
            'resultado': (AUDIT_RESULTS, 'Auditoria: APROVADA ou REPROVADA.'),
        },
        'exempla_registrar_aprovacao': {
            'gate': (GATES, 'Portão humano real do Core; nunca autoaprovar.'),
            'resultado': (APPROVAL_RESULTS, 'Decisão humana: APROVADO ou REJEITADO.'),
        },
        'exempla_transicionar_estado': {
            'estado': (STATES, 'Estado histórico; as transições continuam validadas pelo Core.'),
        },
    }
    for tool in tools:
        fields = tool.get('inputSchema', {}).get('properties', {})
        for field, (values, description) in rules.get(tool['name'], {}).items():
            if field in fields:
                fields[field].update(type='string', enum=list(values), description=description)
        if tool['name'] == 'exempla_registrar_artefato':
            for key in ('tipo', 'status'):
                if key in fields:
                    fields[key]['description'] = 'String aberta no Core; não há enumeração fechada.'
    return tools
