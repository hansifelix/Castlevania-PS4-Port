# Etapa 274 — suporte experimental a Geometry no runtime NVN→Vulkan

## Motivo

A barreira Etapa 258 corretamente rejeitou Geometry enquanto o runtime NVN só reconhecia Vertex, Fragment e Compute. A inspeção das fontes públicas fixadas mostrou que a camada PS4 abaixo já tem um caminho Geometry:

- Vulkan-PS4 ICD, commit \`f4d940b723771b3fe637e8ac0704bb5d6ab19622\`: anuncia \`geometryShader = VK_TRUE\`, aceita \`VK_SHADER_STAGE_GEOMETRY_BIT\` em \`vk_ps4_shader.c\`, armazena \`gs_regs/gs_module\` em \`vk_ps4_pipeline.c\` e possui o caminho \`has_gs\` em \`vk_ps4_command.c\`.
- PSBC, commit \`28697f007862427ebec54388ec972ce6e3545912\`: tem \`PSBC_STAGE_GEOMETRY\`, escreve \`GNM_SHADER_GEOMETRY\`, o tamanho do cabeçalho GS e o offset de código.
- OpenGNM, commit \`4b295ca54c82c83acf308d1c646a2dfa9ae57350\`: define \`GnmGsShader\` e o parser de metadados; o guard de limites Etapa 271 permanece aplicado ao checkout temporário do ICD.

O bloqueio estava acima, no runtime NVN pinado \`4043f21bb4f656d34cd17ba070238c7728d00631\`: Geometry era classificado como Unknown, o seletor gráfico só recolhia slots NVN 0/1, a chave de pipeline armazenava somente VS/FS e o pipeline Vulkan criava dois estágios.

## Mudanças experimentais

O novo \`tools/etapa274/patch_geometry_stage_runtime.py\` modifica somente o checkout temporário do runtime upstream:

1. Adiciona \`ShaderStage::Geometry\` e mapeia SPIR-V execution model 3.
2. Mapeia o estágio para \`VK_SHADER_STAGE_GEOMETRY_BIT\`.
3. Recolhe o slot NVN 2 somente se ele realmente contiver um Geometry shader; slot malformado vira sentinela nulo e continua fail-closed.
4. Mantém slots 3/4 (Tessellation Control/Evaluation) rejeitados e slot 5 (Compute) fora do draw gráfico.
5. Adiciona \`gs\` à \`PipelineKey\` e cria a lista Vulkan VS → GS → FS.
6. Usa as saídas de GS, quando presente, como produtor das entradas FS ao calcular inputs não escritos; sem GS continua usando VS.
7. Mantém um gate explícito no draw: Geometry é refletido e chega ao seletor, mas a chamada é rejeitada antes de layout/pipeline até o ICD PS4 compilar o VS como ES (`PSBC_STAGE_EXPORT`) quando houver GS.

**Por que o gate continua ativo:** no ICD pinado, `vk_ps4_compile_shader_module` ainda mapeia `VK_SHADER_STAGE_VERTEX_BIT` para `PSBC_STAGE_VERTEX`; já o caminho GNM de GS espera `GNM_SHADER_EXPORT`/ES para o estágio anterior. Sem essa conversão, criar o pipeline seria prematuro. O gate evita executar esse caminho incompleto.

A barreira de draw Etapa 264 continua rejeitando ponteiros nulos e stages Unknown antes de layout, overrides ou gather. Não há fallback para Compute nem execução Geometry sem ES.

## Testes e validação planejada

- Patcher com anchors exatos, idempotência, source-drift e symlink fail-closed.
- Teste host do stage flag, seleção do slot Geometry, sentinelas TCS/TES e ausência de estado residual.
- SPIR-V Geometry sintético montado por \`spirv-as\`, validado por \`spirv-val --target-env vulkan1.2\` e refletido pelo parser real do runtime, incluindo array de entradas e output Location.
- Etapa 98 cross-compila os 88 objetos runtime/metadados e 14 adapters PS4 com o patch aplicado, sem AOT nem dados do jogo.

## Limites

Este é suporte experimental de reflexão/seleção e scaffolding de pipeline, não execução Geometry. Nenhum shader comercial foi compilado, nenhum pipeline Geometry foi criado e nenhuma GPU/PS4 foi usada. TCS/TES continuam bloqueados. A próxima etapa técnica é implementar no ICD o compile VS→ES com chave de cache separada, validação de metadados/código e extração de semânticas; só então o gate poderá ser reavaliado. Depois disso ainda serão necessários shaders reais e validação de GPU no PS4. Não remover os guards restantes com base apenas em fixtures.
