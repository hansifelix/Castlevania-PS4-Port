# Etapa 277 — contexto VS→ES e isolamento do cache

Data: 14/12/2026.

## Intervenção preparada

A Etapa 276 localizou o defeito em duas fronteiras públicas fixadas:

- PSBC standalone compilava Vertex sempre com `next_stage = MESA_SHADER_FRAGMENT`, embora a variante de saída possa ser `PSBC_STAGE_EXPORT`.
- O ICD Vulkan-PS4 recebia a lista completa de estágios apenas em `vk_ps4_CreateGraphicsPipelines`, mas não propagava o sucessor até a compilação.
- A chave do pipeline cache combinava o hash do SPIR-V com o `VkShaderStageFlagBits`; assim, VS normal e VS-as-ES podiam colidir.

A Etapa 277 acrescenta um patcher temporário que modifica somente cópias públicas pinadas:

1. Preserva a API antiga `psbc_compile_shader` como wrapper compatível.
2. Adiciona `psbc_compile_shader_ex` com contexto opcional de sucessor.
3. Para VS→GS, define `stage.next_stage = MESA_SHADER_GEOMETRY` antes de `radv_nir_shader_info_init`, `radv_nir_shader_info_pass`, declaração de argumentos e ACO.
4. Faz o builder emitir a variante GNM `PSBC_STAGE_EXPORT` (GnmEsShader), em vez de apenas trocar o cabeçalho depois da compilação.
5. No ICD, deriva a presença de Geometry da lista completa `ci->pStages` e envia o contexto somente ao Vertex desse pipeline.
6. Reserva o bit alto da identidade de estágio do cache para separar VS normal de VS-as-ES em hash, lookup e insert. O estágio Vulkan permanece Vertex.

## Verificação desta etapa

A CI da Etapa 277 clona exatamente:

- PSBC: `28697f007862427ebec54388ec972ce6e3545912`
- ICD Vulkan-PS4: `f4d940b723771b3fe637e8ac0704bb5d6ab19622`

O patcher exige anchors únicos, rejeita symlinks/drift, valida todos os arquivos antes de escrever e é idempotente. Os testes verificam a propagação do contexto, a seleção do tipo GNM Export, a compatibilidade do wrapper antigo e a separação das chaves do cache.

## Limites que continuam

Esta etapa aplica e testa alterações de fonte em clones temporários; **não compila ACO**, não gera um shader GNM real, não prova offsets/semânticas/CRC do GnmEsShader e não executa no PS4. O cross-compile do PSBC/ICD, a inspeção dos dois binários resultantes e a validação da interface VS-ES-GS-FS continuam obrigatórios. O draw guard Geometry permanece fail-closed; Tessellation permanece bloqueado. Nada de EBOOT/PKG, GPU, boot ou gameplay foi produzido.
