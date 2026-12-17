# Etapa 276 — contexto de pipeline chega tarde e precisa participar do cache

Data: 12/12/2026. Auditoria somente de fontes públicas pinadas; nenhuma alteração de ABI ou compilação ACO nesta etapa.

## Achado novo no consumidor Vulkan-PS4

Na revisão `PS4-OpenGNM/vulkan-ps4@f4d940b723771b3fe637e8ac0704bb5d6ab19622`:

- `vk_ps4_CreateShaderModule` armazena uma cópia do SPIR-V. O próprio código reconhece que o estágio não é conhecido em `VkShaderModuleCreateInfo` e adia a compilação.
- Em `vk_ps4_CreateGraphicsPipelines`, o ICD percorre `ci->pStages`; nesse ponto já conhece o conjunto de estágios do pipeline.
- O compilador é chamado como `vk_ps4_compile_shader_module(mod, stage->stage, ...)`. A assinatura atual não recebe o estágio sucessor.
- A chave consultada/inserida no cache usa o hash do SPIR-V e `stage->stage`. Ela não distingue Vertex convencional de Vertex que precisa ser Export Shader (VS-as-ES).

Isso localiza a intervenção no pipeline creation, não no module creation: para um pipeline com GS, a compilação do módulo Vertex deve receber contexto explícito de VS→Geometry e selecionar `PSBC_STAGE_EXPORT`; para VS→FS deve continuar `PSBC_STAGE_VERTEX`.

## Consequência para a API PSBC

Na revisão `PS4-OpenGNM/opengnm-psbc@28697f007862427ebec54388ec972ce6e3545912`, `PsbcCompileOptions` contém target, stage, entrypoint e optimize, sem next-stage/variant. Em `psbc_compile_shader`, o `radv_shader_stage.next_stage` é escolhido por um switch interno; para `MESA_SHADER_VERTEX` ele é sempre Fragment. A RADV pinada marca `info->vs.as_es` quando `next_stage == MESA_SHADER_GEOMETRY`.

Portanto, passar apenas `PSBC_STAGE_EXPORT` hoje não é prova suficiente: o invólucro GNM ES pode ser criado enquanto a compilação ACO ainda usa o caminho de VS normal.

## Plano de implementação — ainda NÃO aplicado

1. Estender a opção de compilação com contexto de sucessor explicitamente validado (ou variante VS normal/ES), mantendo compatibilidade de inicialização zero para os chamadores antigos.
2. Para VS→GS, configurar `stage.next_stage = MESA_SHADER_GEOMETRY` antes de `radv_nir_shader_info_init`, `radv_nir_shader_info_pass`, declaração de argumentos e ACO. Para VS→FS, manter Fragment.
3. No ICD, derivar o contexto do conjunto `ci->pStages` antes de compilar cada módulo; rejeitar combinações inconsistentes ou múltiplos sucessores ambíguos.
4. Incluir a variante/contexto na chave e no lookup/insert do pipeline cache. A chave atual SPIR-V + VkShaderStage não separa VS e VS-as-ES; sem isso, um pipeline pode reutilizar binário compilado para outro sucessor.
5. Só aceitar o binário VS-as-ES após validar `GnmEsShader`, offsets, código, input usage slots e semânticas. Manter draw fail-closed até a cadeia completa passar.

## Testes necessários antes de remover o gate

- Compilar o mesmo SPIR-V Vertex em dois contextos: VS→FS e VS→GS.
- Provar que os contextos RADV vistos pelo shader-info/ACO diferem antes da seleção de instruções.
- Verificar tipo GNM, cabeçalho, tamanho, offsets, CRC e metadados das duas saídas.
- Exercitar colisão negativa do cache: inserir VS normal e consultar VS-as-ES (e vice-versa); ambas devem ser misses independentes.
- Cross-compile do PSBC e ICD com OpenOrbis.

## Limites

Esta etapa é uma auditoria de fluxo de dados e assinatura, não uma correção de produção. Não executou ACO, não gerou shader binário, não usou assets/AOT de Castlevania e não testou GPU/PS4. Geometry/Tessellation continuam bloqueados.