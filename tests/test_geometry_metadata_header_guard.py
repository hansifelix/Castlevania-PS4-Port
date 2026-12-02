#!/usr/bin/env python3
"""Host regression for the exact Geometry metadata guard in the production patch."""
import os
import subprocess
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.etapa271.patch_geometry_metadata_guard import GEOMETRY_PATCH

CASE = GEOMETRY_PATCH[1]

REAL_TYPES = r"""
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#include "gnm_helpers.h"
#include "gnm_shaderbinary.h"
/* Vulkan stage bit is part of the Vulkan API, not OpenGNM's GNM headers. */
#ifndef VK_SHADER_STAGE_GEOMETRY_BIT
#define VK_SHADER_STAGE_GEOMETRY_BIT 0x00000008u
#endif
typedef struct {
    GnmGsStageRegisters gs_regs;
    bool has_gs;
    void *gs_module;
} Pipeline;
static const void *last_shader_address;
static unsigned log_count;
static void vk_ps4_log(const char *fmt, ...) { (void)fmt; ++log_count; }
static void test_sceGnmGsRegsSetAddress(GnmGsStageRegisters *r, void *p) {
    last_shader_address = p;
    r->spishaderpgmlogs = (uint32_t)((uintptr_t)p >> 8);
    r->spishaderpgmhigs = (uint32_t)((uintptr_t)p >> 40);
}
#define sceGnmGsRegsSetAddress test_sceGnmGsRegsSetAddress
"""

FIXTURE_TYPES = r"""
#include <stdio.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdbool.h>

#define GNM_SHADER_FILE_HEADER_ID 0x72646853u
#define VK_SHADER_STAGE_GEOMETRY_BIT 0x00000008u

typedef enum { GNM_SHADER_VERTEX = 1, GNM_SHADER_GEOMETRY = 3 } GnmShaderType;
typedef struct {
    uint32_t magic;
    uint16_t vermajor, verminor;
    uint8_t type, headersizedwords, auxdata, targetgpumodes;
    uint32_t unused;
} GnmShaderFileHeader;
typedef struct {
    uint32_t shadersize : 23;
    uint32_t isusingsrt : 1;
    uint32_t numinputusageslots : 8;
    uint16_t embeddedconstantbufferdqwords;
    uint16_t scratchsizeperthreaddwords;
} GnmShaderCommonData;
typedef struct { uint8_t a,b,c,d; } GnmInputUsageSlot;
typedef struct { uint8_t a,b,c,d; } GnmVertexInputSemantic;
typedef struct { uint8_t a; uint8_t b; } GnmVertexExportSemantic;
typedef struct {
    uint32_t spishaderpgmlogs, spishaderpgmhigs;
    uint32_t spishaderpgmrsrc1gs, spishaderpgmrsrc2gs;
    uint32_t vgtstrmoutconfig, vgtgsoutprimtype, vgtgsinstancecnt;
} GnmGsStageRegisters;
typedef struct {
    GnmShaderCommonData common;
    GnmGsStageRegisters registers;
    uint8_t numinputsemantics, numexportsemantics, unused[2];
} GnmGsShader;
typedef struct {
    GnmShaderType type;
    const GnmShaderFileHeader *fileheader;
    const GnmShaderCommonData *common;
    const void *stage;
    uint32_t stagesize;
    const GnmInputUsageSlot *inputusageslots;
    uint32_t numinputusageslots, numinputsemantics, numexportsemantics;
    const void *shadercode;
    uint32_t shadercodesize;
} GnmShaderMetadata;
typedef struct {
    GnmGsStageRegisters gs_regs;
    bool has_gs;
    void *gs_module;
} Pipeline;
static const void *last_shader_address;
static unsigned log_count;
static void vk_ps4_log(const char *fmt, ...) { (void)fmt; ++log_count; }
static void sceGnmGsRegsSetAddress(GnmGsStageRegisters *r, void *p) {
    last_shader_address = p;
    r->spishaderpgmlogs = (uint32_t)((uintptr_t)p >> 8);
    r->spishaderpgmhigs = (uint32_t)((uintptr_t)p >> 40);
}
"""

def extract_case():
    marker = "case VK_SHADER_STAGE_GEOMETRY_BIT:"
    start = CASE.find(marker)
    if start < 0:
        raise AssertionError("production Geometry case missing")
    return CASE[start:]

def compile_and_run(include_dir=None):
    case = extract_case()
    harness = (REAL_TYPES if include_dir else FIXTURE_TYPES) + r"""
static int run_case(uint32_t stage_bit, void *binary, size_t binary_size,
                    GnmShaderMetadata metadata, Pipeline *pipe, void *mod) {
    switch (stage_bit) {
""" + case + r"""
    default: break;
    }
    return 0;
}
static void setup(uint8_t *buf, size_t *size, size_t header_bytes) {
    memset(buf, 0, 256);
    GnmShaderFileHeader *fh = (GnmShaderFileHeader *)buf;
    fh->magic = GNM_SHADER_FILE_HEADER_ID;
    fh->type = GNM_SHADER_GEOMETRY;
    fh->headersizedwords = (uint8_t)(header_bytes / 4);
    GnmGsShader *gs = (GnmGsShader *)(buf + sizeof(*fh));
    gs->common.shadersize = 44; /* code plus binary-info payload */
    gs->common.numinputusageslots = 1;
    gs->registers.spishaderpgmlogs = (uint32_t)header_bytes;
    gs->registers.vgtgsoutprimtype = 5;
    gs->registers.vgtgsinstancecnt = 7;
    gs->numinputsemantics = 1;
    gs->numexportsemantics = 2;
    *size = sizeof(*fh) + header_bytes + gs->common.shadersize;
}
static GnmShaderMetadata metadata_for(uint8_t *buf, size_t header_bytes) {
    GnmShaderMetadata m = {0};
    m.type = GNM_SHADER_GEOMETRY;
    m.fileheader = (const GnmShaderFileHeader *)buf;
    m.stage = buf + sizeof(GnmShaderFileHeader);
    m.shadercode = (const uint8_t *)m.stage + header_bytes;
    m.shadercodesize = 44;
    return m;
}
static int positive(void) {
    uint8_t buf[256]; size_t size;
    const size_t h = sizeof(GnmGsShader) + 4 + 4 + 4; /* one slot, 1 input, 2 outputs */
    setup(buf, &size, h);
    GnmShaderMetadata m = metadata_for(buf, h);
    Pipeline p = {0}; int mod=9;
    last_shader_address=NULL; log_count=0;
    run_case(VK_SHADER_STAGE_GEOMETRY_BIT, buf, size, m, &p, &mod);
    if (!p.has_gs || p.gs_regs.vgtgsoutprimtype != 5 ||
        p.gs_regs.vgtgsinstancecnt != 7 || p.gs_module != &mod ||
        last_shader_address != (uint8_t *)m.stage + h || log_count) return 1;
    return 0;
}
static int derive_code_pointer(void) {
    uint8_t buf[256]; size_t size;
    const size_t h = sizeof(GnmGsShader) + 12; /* slot + input/output semantic tables */
    setup(buf, &size, h);
    GnmShaderMetadata m = metadata_for(buf, h);
    m.shadercode=NULL; m.shadercodesize=0;
    Pipeline p={0}; int mod=3;
    last_shader_address=NULL; log_count=0;
    run_case(VK_SHADER_STAGE_GEOMETRY_BIT,buf,size,m,&p,&mod);
    if (!p.has_gs || last_shader_address != (uint8_t *)m.stage+h) return 1;
    return 0;
}
static int derived_code_size_positive(void) {
    uint8_t buf[256]; size_t size;
    const size_t h = sizeof(GnmGsShader) + 12;
    setup(buf, &size, h);
    GnmGsShader *gs=(GnmGsShader *)(buf+sizeof(GnmShaderFileHeader));
    gs->common.embeddedconstantbufferdqwords=2;
    size += 32; /* two embedded constant-buffer dwords of 16 bytes each */
    GnmShaderMetadata m=metadata_for(buf,h);
    m.shadercode=NULL; m.shadercodesize=0;
    Pipeline p={0}; int mod=4;
    last_shader_address=NULL; log_count=0;
    run_case(VK_SHADER_STAGE_GEOMETRY_BIT,buf,size,m,&p,&mod);
    if (!p.has_gs || last_shader_address != (uint8_t *)m.stage+h || log_count) return 1;
    return 0;
}
static int derived_code_size_truncated(void) {
    uint8_t buf[256]; size_t size;
    const size_t h = sizeof(GnmGsShader) + 12;
    setup(buf, &size, h);
    GnmGsShader *gs=(GnmGsShader *)(buf+sizeof(GnmShaderFileHeader));
    gs->common.embeddedconstantbufferdqwords=2;
    GnmShaderMetadata m=metadata_for(buf,h);
    m.shadercode=NULL; m.shadercodesize=0;
    Pipeline p={0}; int mod=5;
    last_shader_address=NULL; log_count=0;
    run_case(VK_SHADER_STAGE_GEOMETRY_BIT,buf,size,m,&p,&mod);
    if (p.has_gs || last_shader_address || !log_count || p.gs_module != &mod) return 1;
    return 0;
}
static int binary_end_overflow(void) {
    uint8_t buf[256]; size_t size;
    const size_t h = sizeof(GnmGsShader) + 12;
    setup(buf,&size,h);
    GnmShaderMetadata m=metadata_for(buf,h);
    Pipeline p={0}; int mod=6;
    last_shader_address=NULL; log_count=0;
    run_case(VK_SHADER_STAGE_GEOMETRY_BIT,buf,(size_t)-1,m,&p,&mod);
    if (p.has_gs || last_shader_address || !log_count || p.gs_module != &mod) return 1;
    return 0;
}
static int rejects(size_t header_bytes, size_t binary_size, int wrong_type,
                   int wrong_magic, int bad_code_offset, int bad_code_size,
                   int bad_code_pointer, int bad_stage_pointer, int bad_header_pointer) {
    uint8_t buf[256]; size_t size;
    setup(buf,&size,header_bytes);
    if (binary_size != (size_t)-1) size=binary_size;
    GnmShaderMetadata m=metadata_for(buf,header_bytes);
    GnmGsShader *gs=(GnmGsShader *)(buf+sizeof(GnmShaderFileHeader));
    if (wrong_type) m.type=GNM_SHADER_VERTEX;
    if (wrong_magic) ((GnmShaderFileHeader *)buf)->magic=0;
    if (bad_code_offset) gs->registers.spishaderpgmlogs=(uint32_t)(header_bytes-4);
    if (bad_code_size) m.shadercodesize=1000;
    if (bad_code_pointer) m.shadercode=(uint8_t *)m.stage+header_bytes+1;
    if (bad_stage_pointer) m.stage=buf+size;
    if (bad_header_pointer) m.fileheader=(const GnmShaderFileHeader *)(buf+size);
    Pipeline p={0}; int mod=2;
    last_shader_address=NULL; log_count=0;
    run_case(VK_SHADER_STAGE_GEOMETRY_BIT,buf,size,m,&p,&mod);
    if (p.has_gs || last_shader_address || !log_count || p.gs_module != &mod) return 1;
    return 0;
}
int main(void) {
    if (positive()) return 1;
    if (derive_code_pointer()) return 2;
    if (derived_code_size_positive()) return 12;
    if (derived_code_size_truncated()) return 13;
    if (binary_end_overflow()) return 14;
    if (rejects(sizeof(GnmGsShader),-1,0,0,0,0,0,0,0)) return 3; /* table bytes missing */
    if (rejects(sizeof(GnmGsShader)+12,-1,0,0,1,0,0,0,0)) return 4;
    if (rejects(sizeof(GnmGsShader)+12,-1,0,0,0,1,0,0,0)) return 5;
    if (rejects(sizeof(GnmGsShader)+12,-1,0,0,0,0,1,0,0)) return 6;
    if (rejects(sizeof(GnmGsShader)+12,-1,1,0,0,0,0,0,0)) return 7;
    if (rejects(sizeof(GnmGsShader)+12,-1,0,1,0,0,0,0,0)) return 8;
    if (rejects(sizeof(GnmGsShader)+12,16+sizeof(GnmGsShader)+11,0,0,0,0,0,0,0)) return 9;
    if (rejects(sizeof(GnmGsShader)+12,-1,0,0,0,0,0,1,0)) return 10;
    if (rejects(sizeof(GnmGsShader)+12,-1,0,0,0,0,0,0,1)) return 11;
    puts("LINGSHU271_GEOMETRY_HEADER_BOUNDS=PASS_14_HOST_CASES_SYNTHETIC");
    return 0;
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "guard.c"
        exe = Path(tmp) / "guard"
        src.write_text(harness, encoding="utf-8")
        cc = os.environ.get("CC", "cc")
        cmd = [cc, "-std=c11", "-Wall", "-Wextra", "-Werror"]
        if include_dir:
            cmd.extend(["-I", str(include_dir)])
        cmd.extend([str(src), "-o", str(exe)])
        subprocess.run(cmd, check=True)
        subprocess.run([str(exe)], check=True)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--include-dir", help="compile against pinned OpenGNM headers instead of fixture structs")
    args = parser.parse_args()
    compile_and_run(args.include_dir)
