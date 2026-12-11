#include <cmath>
#include <cstdio>
#include <cstring>
#include <cstdint>
struct RGBA { uint8_t r, g, b, a; };
struct LoadedVertex {
    float x, y, z, w;
    float u, v;
    struct RGBA color;
    float nx, ny, nz;
    float pos[3];
    float ldir[2][3];
    float lcol[2][3];
    uint8_t clip_rej;
};
#include "helper.inc"
static int fails = 0;
static void check(const char* what, float got, float want) {
    if (fabsf(got - want) > 1e-4f) { printf("FAIL %s: got %f want %f\n", what, got, want); fails++; }
}
int main() {
    // flat floor, normal +Y, u along +X, v along +Z (texture v grows with z)
    LoadedVertex a, b, c; memset(&a, 0, sizeof a); b = a; c = a;
    a.pos[0] = 0; a.pos[1] = 0; a.pos[2] = 0;  a.u = 0;   a.v = 0;
    b.pos[0] = 1; b.pos[1] = 0; b.pos[2] = 0;  b.u = 32;  b.v = 0;
    c.pos[0] = 0; c.pos[1] = 0; c.pos[2] = 1;  c.u = 0;   c.v = 32;
    LoadedVertex* vs[3] = { &a, &b, &c };
    for (auto* p : vs) { p->ny = 1.0f; p->ldir[0][1] = 1.0f; p->lcol[0][0] = 0.5f;           // light 0 straight above
                         p->ldir[1][0] = 1.0f; p->lcol[1][1] = 0.25f; }                      // light 1 along +X
    float out[3][12] = {};
    ComputeTangentSpaceLights(vs, out);
    check("above: Lx", out[0][0], 0); check("above: Ly", out[0][1], 0); check("above: Lz", out[0][2], 1);
    check("+X light: Lx (along tangent)", out[0][3], 1); check("+X light: Ly", out[0][4], 0); check("+X light: Lz", out[0][5], 0);
    check("colour0.r", out[0][6], 0.5f); check("colour1.g", out[0][10], 0.25f);
    // light along +Z should land on the bitangent (v grows with z)
    for (auto* p : vs) { p->ldir[1][0] = 0; p->ldir[1][2] = 1.0f; }
    ComputeTangentSpaceLights(vs, out);
    check("+Z light: Lx", out[1][3], 0); check("+Z light: Ly (bitangent)", out[1][4], 1);
    // mirrored UVs (v grows with -z): bitangent must follow the UVs, so +Z light gives Ly = -1
    a.v = 0; b.v = 0; c.v = -32;
    ComputeTangentSpaceLights(vs, out);
    check("mirrored: Ly", out[1][4], -1);
    // tilted surface: normal +X, plane YZ, u along +Y, v along +Z; light from +X is straight on
    for (auto* p : vs) { p->nx = 1; p->ny = 0; p->ldir[0][0] = 1; p->ldir[0][1] = 0; p->ldir[1][2] = 0; }
    a.pos[0] = 0; a.pos[1] = 0; a.pos[2] = 0; a.u = 0; a.v = 0;
    b.pos[0] = 0; b.pos[1] = 1; b.pos[2] = 0; b.u = 32; b.v = 0;
    c.pos[0] = 0; c.pos[1] = 0; c.pos[2] = 1; c.u = 0; c.v = 32;
    float out2[3][12] = {}; ComputeTangentSpaceLights(vs, out2);
    check("wall: Lz", out2[0][2], 1); check("wall: Lx", out2[0][0], 0);
    // degenerate UVs and unlit vertices leave zeros
    a.u = b.u = c.u = 0; float out3[3][12] = {}; ComputeTangentSpaceLights(vs, out3);
    for (int k = 0; k < 12; k++) check("degenerate", out3[0][k], 0);
    printf(fails ? "SOME CHECKS FAILED\n" : "all tangent-space checks passed\n");
    return fails;
}
