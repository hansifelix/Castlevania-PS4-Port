# Etapas 277–279 — contexto VS→ES e isolamento do cache

Data: 14–17/12/2026.

## Etapa 277 — intervenção preparada

A Etapa 276 localizou o defeito em duas fronteiras públicas fixadas:

- PSBC standalone compilava Vertex sempre com `next_stage = MESA_SHADER_FRAGMENT`, embora a variante de saída possa ser `PSBC_STAGE_EXPORT`.
- O ICD Vulkan-PS4 recebia a lista completa de estágios apenas em `vk_ps4_CreateGraphicsPipelines`, mas não propagava o sucessor até a compilação.
- A chave do pipeline cache combinava o hash do SPIR-V com o `VkShaderStageFlagBits`; VS normal e VS-as-ES podiam colidir.

A Etapa 277 adiciona um patcher temporário em clones públicos pinados:

1. Preserva a API antiga `psbc_compile_shader` como wrapper compatível.
2. Adiciona `psbc_compile_shader_ex` com contexto opcional de sucessor.
3. Para VS→GS, define `stage.next_stage = MESA_SHADER_GEOMETRY` antes de RADV shader-info, argumentos e ACO.
4. Faz o builder emitir a variante GNM `PSBC_STAGE_EXPORT` (`GnmEsShader`), em vez de apenas trocar o cabeçalho depois da compilação.
5. No ICD, deriva Geometry da lista completa de estágios e envia contexto somente ao Vertex.
6. Reserva um bit da identidade do cache para separar VS normal de VS-as-ES em hash, lookup e insert.

## Etapa 278 — contrato do consumidor RADV e mapeamento GNM

A auditoria de fontes pinadas confirmou que:

- `PSBC_STAGE_EXPORT` continua sendo `MESA_SHADER_VERTEX` para o compilador.
- O builder o mapeia para `GNM_SHADER_VERTEX`, `GNM_SHB_VS_ES` e `sizeof(GnmEsShader)`.
- O RADV pinado recebe `next_stage=GEOMETRY`, define `info->vs.as_es` e calcula `esgs_itemsize` antes do lowering/ACO.

Isso confirma o contrato de seleção, não que ACO produza um shader ES executável nem que a interface ES→GS esteja correta para o jogo.

## Etapa 279 — ABI do cabeçalho ES

Foi acrescentado um fixture C compilado contra OpenGNM pinado em `4b295ca54c82c83acf308d1c646a2dfa9ae57350`. Ele verifica:

- `sizeof(GnmEsShader) == 0x1c`, bloco de registradores com 0x10 bytes e offsets dos quatro registradores ES;
- offsets de `numinputsemantics` e `numexportsemantics`;
- gravação/leitura dos campos e discriminador `GNM_SHB_VS_ES`.

A auditoria de fonte também exige os campos do inicializador de produção: tamanho do código + `GnmShaderBinaryInfo`, slots de uso, registradores ES, contagens de semânticas e cópia do `GnmEsShader` para o buffer.

## Fontes fixadas

- PSBC: `28697f007862427ebec54388ec972ce6e3545912`
- ICD Vulkan-PS4: `f4d940b723771b3fe637e8ac0704bb5d6ab19622`
- OpenGNM: `4b295ca54c82c83acf308d1c646a2dfa9ae57350`

## Limites

O fixture valida ABI/layout e campos com dados sintéticos; não executa `psbc_compile_shader_ex`, não compila ACO, não gera shader comercial, não prova semânticas/offsets de um shader do jogo e não executa no PS4. A Etapa 277 ainda precisa de compilação cruzada efetiva do PSBC/ICD alterados e inspeção de um binário ES real produzido por ACO. O draw guard Geometry permanece fail-closed; tessellation permanece bloqueada. Sem GPU, EBOOT, PKG, boot ou gameplay nesta validação.
