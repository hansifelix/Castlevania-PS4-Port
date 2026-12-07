# Etapa 275 — auditoria do caminho Geometry/Export no PSBC pinado

## Correção factual importante

A documentação da Etapa 274 descreveu incorretamente o resultado do compilador PSBC para Geometry. A revisão fixada `PS4-OpenGNM/opengnm-psbc@28697f007862427ebec54388ec972ce6e3545912` **já constrói um cabeçalho Geometry nativo**:

- `psbc_to_mesa_stage(PSBC_STAGE_GEOMETRY)` seleciona `MESA_SHADER_GEOMETRY`.
- `gnmshtype` seleciona `GNM_SHADER_GEOMETRY`.
- `shbintype` seleciona `GNM_SHB_GS`.
- `headershsize` usa `sizeof(GnmGsShader)`.
- `buildshaderbinary` cria `GnmGsShader`, incluindo primitive de saída, invocações, recursos e semânticas de entrada/saída.

Logo, o comentário antigo no ICD que diz que o PSBC “currently maps GS to GNM_SHADER_VERTEX” está desatualizado em relação à revisão PSBC pinada. A Etapa 274 não deve usar esse comentário como justificativa técnica.

## O bloqueio verdadeiro para o pipeline GS

A mesma revisão PSBC também tem o caminho separado `PSBC_STAGE_EXPORT`:

- é compilado como variante de Vertex (`MESA_SHADER_VERTEX`);
- emite `GNM_SHADER_VERTEX`, `GNM_SHB_VS_ES` e `GnmEsShader`;
- a documentação pública chama isso de VS como Export Shader (ES).

Mas o API `PsbcCompileOptions` só oferece target, stage, entrypoint e optimize. No compilador standalone, `MESA_SHADER_VERTEX` recebe `next_stage = MESA_SHADER_FRAGMENT`; não há contexto de pipeline para marcar a variante VS como ES quando o próximo estágio é Geometry. Portanto, apenas chamar PSBC com `PSBC_STAGE_EXPORT` não prova que o ACO produziu a variante correta, nem que os exports/interfaces entre VS/ES/GS/FS estão coerentes.

A etapa 274 mantém corretamente o draw Geometry bloqueado antes de criar pipeline. O próximo trabalho de engenharia deve ser estudar como introduzir contexto explícito de próximo estágio/variante no compilador, e validar as implicações em `radv_nir_shader_info_init`, `radv_nir_shader_info_pass`, `radv_declare_shader_args`, export semantics, GS copy shader e cache. Não remover o gate até haver teste de compilação com SPIR-V sintético que inspecione os metadados PS4 resultantes.

## Testes

`tests/test_psbc_geometry_stage_contract.py` baixa a revisão exata do PSBC e verifica os mapeamentos de Geometry e Export, a construção dos cabeçalhos e o grafo standalone de estágios. É um teste de contrato de fonte; **não** compila ACO, não prova binários PS4 e não usa shaders comerciais.

## Limites

Nenhum shader de Castlevania, AOT, RomFS/ExeFS, chave ou binário comercial é usado. Nenhuma GPU ou PS4 é executada. TCS/TES continuam bloqueados. A Etapa 275 corrige a base factual e delimita a próxima investigação; não habilita gameplay Geometry.
