#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <gnm_shaderbinary.h>

_Static_assert(sizeof(GnmShaderCommonData) == 0x08, "common data ABI drift");
_Static_assert(sizeof(GnmEsStageRegisters) == 0x10, "ES registers ABI drift");
_Static_assert(sizeof(GnmEsShader) == 0x1c, "ES header ABI drift");
_Static_assert(offsetof(GnmEsShader, common) == 0x00, "common offset");
_Static_assert(offsetof(GnmEsShader, registers) == 0x08, "register block offset");
_Static_assert(offsetof(GnmEsShader, registers.spishaderpgmloes) == 0x08, "ES program low offset");
_Static_assert(offsetof(GnmEsShader, registers.spishaderpgmhies) == 0x0c, "ES program high offset");
_Static_assert(offsetof(GnmEsShader, registers.spishaderpgmrsrc1es) == 0x10, "ES resource1 offset");
_Static_assert(offsetof(GnmEsShader, registers.spishaderpgmrsrc2es) == 0x14, "ES resource2 offset");
_Static_assert(offsetof(GnmEsShader, numinputsemantics) == 0x18, "ES input semantic count offset");
_Static_assert(offsetof(GnmEsShader, numexportsemantics) == 0x19, "ES export semantic count offset");

int main(void) {
    GnmEsShader es;
    memset(&es, 0, sizeof(es));
    es.common.shadersize = 0x120 + sizeof(GnmShaderBinaryInfo);
    es.common.numinputusageslots = 2;
    es.registers.spishaderpgmloes = 0x12345678u;
    es.registers.spishaderpgmhies = 0xffffffffu;
    es.registers.spishaderpgmrsrc1es = 0x11111111u;
    es.registers.spishaderpgmrsrc2es = 0x22222222u;
    es.numinputsemantics = 3;
    es.numexportsemantics = 4;

    assert(es.common.shadersize == 0x120 + sizeof(GnmShaderBinaryInfo));
    assert(es.common.numinputusageslots == 2);
    assert(es.registers.spishaderpgmloes == 0x12345678u);
    assert(es.registers.spishaderpgmhies == 0xffffffffu);
    assert(es.registers.spishaderpgmrsrc1es == 0x11111111u);
    assert(es.registers.spishaderpgmrsrc2es == 0x22222222u);
    assert(es.numinputsemantics == 3);
    assert(es.numexportsemantics == 4);

    GnmShaderBinaryInfo info;
    memset(&info, 0, sizeof(info));
    info.type = GNM_SHB_VS_ES;
    assert(info.type == GNM_SHB_VS_ES);
    assert(GNM_SHADER_EXPORT == 0x5);
    return 0;
}
