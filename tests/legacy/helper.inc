// Light directions in each vertex's tangent space (T along +u, B along +v of the diffuse UVs).
// out[i] = [L0.xyz, L1.xyz, colour0.rgb, colour1.rgb]. The caller zero-fills it; it stays zero (no effect)
// when the triangle has no usable UV mapping or the vertex is not lit.
static void ComputeTangentSpaceLights(LoadedVertex* const v[3], float out[3][12]) {
    float e1[3], e2[3];
    for (int k = 0; k < 3; k++) {
        e1[k] = v[1]->pos[k] - v[0]->pos[k];
        e2[k] = v[2]->pos[k] - v[0]->pos[k];
    }
    float du1 = (v[1]->u - v[0]->u) / 32.0f, dv1 = (v[1]->v - v[0]->v) / 32.0f;
    float du2 = (v[2]->u - v[0]->u) / 32.0f, dv2 = (v[2]->v - v[0]->v) / 32.0f;
    float det = du1 * dv2 - du2 * dv1;
    if (fabsf(det) < 1e-6f) {
        return;
    }
    float r = 1.0f / det;
    float T[3], B[3];
    for (int k = 0; k < 3; k++) {
        T[k] = (e1[k] * dv2 - e2[k] * dv1) * r;
        B[k] = (e2[k] * du1 - e1[k] * du2) * r;
    }
    for (int i = 0; i < 3; i++) {
        float N[3] = { v[i]->nx, v[i]->ny, v[i]->nz };
        float nlen = sqrtf(N[0] * N[0] + N[1] * N[1] + N[2] * N[2]);
        if (nlen < 0.01f) {
            continue;
        }
        for (int k = 0; k < 3; k++) {
            N[k] /= nlen;
        }
        float dnt = N[0] * T[0] + N[1] * T[1] + N[2] * T[2];
        float Tp[3] = { T[0] - N[0] * dnt, T[1] - N[1] * dnt, T[2] - N[2] * dnt };
        float tlen = sqrtf(Tp[0] * Tp[0] + Tp[1] * Tp[1] + Tp[2] * Tp[2]);
        if (tlen < 1e-6f) {
            continue;
        }
        for (int k = 0; k < 3; k++) {
            Tp[k] /= tlen;
        }
        float Bp[3] = { N[1] * Tp[2] - N[2] * Tp[1], N[2] * Tp[0] - N[0] * Tp[2], N[0] * Tp[1] - N[1] * Tp[0] };
        if (Bp[0] * B[0] + Bp[1] * B[1] + Bp[2] * B[2] < 0.0f) {
            Bp[0] = -Bp[0];
            Bp[1] = -Bp[1];
            Bp[2] = -Bp[2];
        }
        for (int li = 0; li < 2; li++) {
            const float* L = v[i]->ldir[li];
            out[i][li * 3 + 0] = L[0] * Tp[0] + L[1] * Tp[1] + L[2] * Tp[2];
            out[i][li * 3 + 1] = L[0] * Bp[0] + L[1] * Bp[1] + L[2] * Bp[2];
            out[i][li * 3 + 2] = L[0] * N[0] + L[1] * N[1] + L[2] * N[2];
            for (int c = 0; c < 3; c++) {
                out[i][6 + li * 3 + c] = v[i]->lcol[li][c];
            }
        }
    }
}

