/* SPDX-License-Identifier: MIT
 * Host test of s21_air_math.h: each function on constants, folded by NIR's own
 * constant folder and compared with libm or with a value worked out here. The
 * simd_* functions need a GPU; only that they build valid NIR is checked.
 * test-air-math.sh builds and runs it.
 */
#include <stdio.h>

#include "nir.h"
#include "s21_air_math.h"
#include "util/half_float.h"

static int failed, run;
static const nir_shader_compiler_options options;

/* the value of OP on N operands of COMPS components, 32 bits each */
static bool
eval(const char *op, const char *sub, const char *sub2, unsigned n, unsigned comps,
     const uint32_t in[][4], bool is_float, bool is_signed, uint32_t out[4])
{
   nir_builder b = nir_builder_init_simple_shader(MESA_SHADER_COMPUTE, &options, "t");
   nir_def *a[4] = { 0 };
   for (unsigned i = 0; i < n; i++) {
      nir_const_value v[4];
      for (unsigned k = 0; k < comps; k++)
         v[k] = nir_const_value_for_uint(in[i][k], 32);
      a[i] = nir_build_imm(&b, comps, 32, v);
   }
   nir_def *r = NULL;
   if (s21_air_math_args(op, sub, sub2) == n)
      r = s21_air_math(&b, op, sub, sub2, a, is_float, is_signed, 32);
   if (!r) {
      printf("FAIL %s.%s.%s is not known\n", op, sub, sub2);
      failed++;
      return false;
   }
   unsigned nc = r->num_components;
   nir_def *addr = nir_imm_int64(&b, 0);
   nir_intrinsic_instr *st = nir_store_global(&b, r, addr);
   nir_validate_shader(b.shader, op);
   nir_lower_undef_to_zero(b.shader, NULL);   /* the format helpers leave one half undefined */
   nir_opt_constant_folding(b.shader);
   bool constant = nir_src_is_const(st->src[0]);
   for (unsigned k = 0; constant && k < nc; k++)
      out[k] = nir_src_comp_as_uint(st->src[0], k);
   ralloc_free(b.shader);
   if (!constant && strncmp(op, "simd_", 5)) {
      printf("FAIL %s does not fold (%s.%s)\n", op, sub, sub2);
      failed++;
   }
   return constant;
}

static void
near(const char *op, float x, float y, float z, unsigned n, double want, double tol)
{
   const uint32_t in[3][4] = { { fui(x) }, { fui(y) }, { fui(z) } };
   uint32_t out[4];
   run++;
   if (!eval(op, "f32", "", n, 1, in, true, false, out))
      return;
   double got = uif(out[0]);
   bool same = got == want && signbit(got) == signbit(want);
   if (!same && !(fabs(got - want) <= tol * fmax(fabs(want), 1e-30)) &&
       !(isnan(got) && isnan(want))) {
      printf("FAIL %s(%g, %g, %g) = %.9g, want %.9g\n", op, x, y, z, got, want);
      failed++;
   }
}

static void
same(const char *op, const char *sub, uint32_t x, uint32_t y, uint32_t z, unsigned n, uint32_t want)
{
   const uint32_t in[3][4] = { { x }, { y }, { z } };
   uint32_t out[4];
   run++;
   if (eval(op, sub, "i32", n, 1, in, false, sub[0] == 's', out) && out[0] != want) {
      printf("FAIL %s.%s(%08x, %08x, %08x) = %08x, want %08x\n", op, sub, x, y, z, out[0], want);
      failed++;
   }
}

static void
packs(const char *sub, const char *sub2, float r, float g, float bl, float al, uint32_t want)
{
   const uint32_t in[1][4] = { { fui(r), fui(g), fui(bl), fui(al) } };
   uint32_t out[4];
   run++;
   if (eval("pack", sub, sub2, 1, 4, in, false, false, out) && out[0] != want) {
      printf("FAIL pack.%s.%s = %08x, want %08x\n", sub, sub2, out[0], want);
      failed++;
   }
}

static void
unpacks(const char *sub, const char *sub2, uint32_t word, unsigned nc, const double *want)
{
   const uint32_t in[1][4] = { { word } };
   uint32_t out[4];
   run++;
   if (!eval("unpack", sub, sub2, 1, 1, in, true, false, out))
      return;
   for (unsigned k = 0; k < nc; k++)
      if (fabs(uif(out[k]) - want[k]) > 2e-6) {
         printf("FAIL unpack.%s.%s(%08x)[%u] = %g, want %g\n", sub, sub2, word, k, uif(out[k]), want[k]);
         failed++;
      }
}

int
main(void)
{
   glsl_type_singleton_init_or_ref();
   static const float all[] = { 0.0f, 0.01f, -0.01f, 0.2f, -0.24f, 0.26f, 0.5f, -0.5f, 0.75f, -0.9f,
                                1.0f, -1.0f, 1.5f, 2.0f, -2.5f, 3.25f, 10.0f, -100.0f };
   for (unsigned i = 0; i < ARRAY_SIZE(all); i++) {
      double x = all[i], t = x - 2 * floor(x / 2), q = 2 * t == floor(2 * t) ? 0 : 1;
      double s = sin(M_PI * t), c = cos(M_PI * t);
      /* whole and half values have to be right, not just close */
      near("sinpi", x, 0, 0, 1, q ? s : copysign(round(s), s), q ? 2e-6 : 1);
      near("cospi", x, 0, 0, 1, q ? c : round(c), q ? 2e-6 : 1);
      near("asinh", x, 0, 0, 1, asinh(x), 3e-5);
      if (fabs(x) < 1)
         near("atanh", x, 0, 0, 1, atanh(x), 3e-5);
      if (x >= 1)
         near("acosh", x, 0, 0, 1, acosh(x), 1e-6);
      near("fdim", x, 0.3f, 0, 2, fdimf(x, 0.3f), 0);
      near("copysign", x, -0.0f, 0, 2, copysign(x, -1), 0);
   }
   near("tanpi", 0.25f, 0, 0, 1, 1, 1e-6);
   near("tanpi", 1.1f, 0, 0, 1, tan(M_PI * (double)1.1f), 3e-6);
   for (int p = 0; p < 6; p++) {
      static const float v[6][3] = { { 1, 2, 3 }, { 1, 3, 2 }, { 2, 1, 3 }, { 2, 3, 1 }, { 3, 1, 2 }, { 3, 2, 1 } };
      near("fmin3", v[p][0], v[p][1], v[p][2], 3, 1, 0);
      near("fmedian3", v[p][0], v[p][1], v[p][2], 3, 2, 0);
      near("fmax3", v[p][0], v[p][1], v[p][2], 3, 3, 0);
   }
   same("min3", "s", 5, -7, 2, 3, -7);
   same("min3", "u", 5, -7, 2, 3, 2);
   same("max3", "s", 5, -7, 2, 3, 5);
   same("median3", "u", 5, -7, 2, 3, 5);
   same("median3", "s", 5, -7, 2, 3, 2);
   same("hadd", "u", 0xffffffff, 0xfffffffe, 0, 2, 0xfffffffe);
   same("rhadd", "u", 0xffffffff, 0xfffffffe, 0, 2, 0xffffffff);
   same("hadd", "s", -3, 0, 0, 2, -2);
   same("rhadd", "s", -3, 0, 0, 2, -1);
   same("mad_hi", "u", 0x80000000, 6, 1, 3, 4);
   same("mad_hi", "s", -1, 6, 1, 3, 0);
   same("mad_sat", "s", 0x7fffffff, 2, 5, 3, 0x7fffffff);
   same("mad_sat", "s", 0x80000000, 2, 5, 3, 0x80000000);
   same("mad_sat", "u", 0xffffffff, 2, 5, 3, 0xffffffff);
   same("mad_sat", "u", 3, 4, 5, 3, 17);
   same("mul24", "u", 1000, 1000, 0, 2, 1000000);
   same("mad24", "s", -3, 4, 5, 3, -7);

   packs("unorm", "rgb10a2", 1, 0, 0.5f, 1, 0xe00003ff);
   packs("unorm", "rgb10a2", 9, -4, NAN, 0, 0x000003ff);
   packs("snorm", "rgb10a2", -1, 1, 0, 1, 0x4007fe01);
   packs("unorm", "rgb565", 1, 0, 1, 0, 0xf81f);
   packs("unorm4x8", "srgb", 1, 0, 0.21404114f, 0.5f, 0x808000ff);
   unpacks("unorm", "rgb10a2", 0xc00003ff, 4, (double[]){ 1, 0, 0, 1 });
   unpacks("snorm", "rgb10a2", 0x4007fe01, 4, (double[]){ -1, 1, 0, 1 });
   unpacks("unorm", "rgb565", 0xf81f, 3, (double[]){ 1, 0, 1 });
   unpacks("snorm4x8", "v4f32", 0x7f810080, 4, (double[]){ -1, 0, -1, 1 });
   unpacks("unorm2x16", "v2f32", 0xffff0000, 2, (double[]){ 0, 1 });
   unpacks("snorm2x16", "v2f32", 0x7fff8000, 2, (double[]){ -1, 1 });
   unpacks("unorm4x8", "srgb", 0x80bc00ff, 4, (double[]){ 1, 0, 0.5028865, 128 / 255.0 });
   packs("unorm", "rg11b10f", 1, 2, 0.5f, 0, (0x3c0u) | (0x400u << 11) | (0x1c0u << 22));
   unpacks("unorm", "rg11b10f", 0x3c0u | 0x400u << 11 | 0x1c0u << 22, 3, (double[]){ 1, 2, 0.5 });
   packs("unorm", "rgb9e5", 1, 1, 1, 0, 0x84020100);
   unpacks("unorm", "rgb9e5", 0x84020100, 3, (double[]){ 1, 1, 1 });

   static const char *simd[] = { "simd_product", "simd_min", "simd_max", "simd_and", "simd_or", "simd_xor",
                                 "simd_prefix_exclusive_sum", "simd_prefix_inclusive_sum",
                                 "simd_prefix_exclusive_product", "simd_prefix_inclusive_product" };
   for (unsigned i = 0; i < ARRAY_SIZE(simd); i++) {
      uint32_t in[1][4] = { { 7 } }, out[4];
      eval(simd[i], "u", "i32", 1, 1, in, false, false, out);
      run++;
   }
   run++;
   if (s21_air_math_args("sample_texture_2d", "v4f32", "") || s21_air_math_args("simd_sum", "f32", "") ||
       s21_air_math_args("unpack", "unorm4x8", "v4f32") || s21_air_math_args("pack", "unorm4x8", "v4f32")) {
      printf("FAIL claims a name of another family\n");
      failed++;
   }
   printf("s21_air_math: %d checks, %d failed\n", run, failed);
   glsl_type_singleton_decref();
   return failed != 0;
}
