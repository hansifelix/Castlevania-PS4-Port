#include "nvn_shaders.h"

#include <cstdint>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 2) return 10;
    std::ifstream in(argv[1], std::ios::binary);
    if (!in) return 11;
    in.seekg(0, std::ios::end);
    const auto bytes = in.tellg();
    if (bytes <= 0 || (bytes % 4) != 0) return 12;
    in.seekg(0, std::ios::beg);
    std::vector<uint32_t> words(static_cast<size_t>(bytes) / 4);
    in.read(reinterpret_cast<char*>(words.data()), static_cast<std::streamsize>(bytes));
    if (!in) return 13;

    nx::nvn::ShaderReflection reflection;
    std::string error;
    if (!nx::nvn::reflect_spirv(words.data(), words.size(), reflection, &error)) {
        std::fprintf(stderr, "valid Geometry execution model rejected: %s\n", error.c_str());
        return 1;
    }
    if (reflection.stage != nx::nvn::ShaderStage::Geometry || reflection.entry != "main") {
        std::fprintf(stderr, "Geometry stage or entrypoint misclassified\n");
        return 2;
    }
    if (reflection.inputs.size() != 1 || reflection.inputs[0].location != 0 || reflection.inputs[0].array != 3) {
        std::fprintf(stderr, "Geometry input array reflection mismatch\n");
        return 3;
    }
    if (reflection.outputs.size() != 1 || reflection.outputs[0].location != 0) {
        std::fprintf(stderr, "Geometry output location reflection mismatch\n");
        return 4;
    }
    std::puts("LINGSHU274_GEOMETRY_SPIRV_REFLECTION=PASS_INPUT_ARRAY_AND_OUTPUT_LOCATION");
    return 0;
}
