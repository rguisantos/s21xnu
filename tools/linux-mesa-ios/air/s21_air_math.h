/* SPDX-License-Identifier: BSD-2-Clause-Patent
 *
 * S21_AIR (S21AIR124): AIR arithmetic, packing and reduction functions that
 * air_intrinsics.c did not know, rewritten in C for the S21 Ultra port from
 * userland/metal/compiler/builtins.cpp of AetherMetal, commit 7b8ad46:
 *   https://github.com/AristraHane/AetherMetal
 *   Copyright (c) 2026 yzddmr6 and contributors (TurnipMetal)
 *   Copyright (c) 2026 @hane.fly and contributors
 * Licence text: LICENSE.aethermetal. A few differ from the original; each says why.
 *
 * Kept free of the frontend's own types, so that test_s21_air_math.c can run
 * every function on constants and compare it with libm.
 */
#ifndef S21_AIR_MATH_H
#define S21_AIR_MATH_H

#include <math.h>
#include <string.h>

#include "nir_builder.h"
#include "nir_format_convert.h"

static inline nir_def *
s21m_like(nir_builder *b, nir_def *x, double v)
{
   return nir_imm_floatN_t(b, v, x->bit_size);
}

/* Mesa 26.2 has no nir_copysign; integer operations, so fast math leaves a zero's sign */
static inline nir_def *
s21m_copysign(nir_builder *b, nir_def *x, nir_def *sign)
{
   const uint64_t top = 1ull << (x->bit_size - 1);
   return nir_ior(b, nir_iand_imm(b, x, top - 1), nir_iand_imm(b, sign, top));
}

/* Horner, highest power first */
static inline nir_def *
s21m_poly(nir_builder *b, nir_def *x, const double *k, unsigned n)
{
   nir_def *sum = s21m_like(b, x, k[0]);
   for (unsigned i = 1; i < n; i++)
      sum = nir_fadd_imm(b, nir_fmul(b, sum, x), k[i]);
   return sum;
}

/* The closed forms cancel near zero, where the odd series is exact. */
static inline nir_def *
s21m_near_zero(nir_builder *b, nir_def *x, double limit, const double *odd, unsigned n,
               nir_def *otherwise)
{
   nir_def *series = nir_fmul(b, x, s21m_poly(b, nir_fmul(b, x, x), odd, n));
   return nir_bcsel(b, nir_flt_imm(b, nir_fabs(b, x), limit), series, otherwise);
}

static inline nir_def *
s21m_ln(nir_builder *b, nir_def *x)
{
   return nir_fmul_imm(b, nir_flog2(b, x), M_LN2);
}

static inline nir_def *
s21m_asinh(nir_builder *b, nir_def *x)
{
   static const double k[] = { -5.0 / 112, 3.0 / 40, -1.0 / 6, 1 };
   nir_def *y = nir_fabs(b, x);
   nir_def *far = s21m_ln(b, nir_fadd(b, y, nir_fsqrt(b, nir_fadd_imm(b, nir_fmul(b, y, y), 1))));
   return s21m_near_zero(b, x, 0.25, k, 4, s21m_copysign(b, far, x));
}

static inline nir_def *
s21m_atanh(nir_builder *b, nir_def *x)
{
   static const double k[] = { 1.0 / 9, 1.0 / 7, 1.0 / 5, 1.0 / 3, 1 };
   nir_def *far = nir_fmul_imm(b, s21m_ln(b, nir_fdiv(b, nir_fadd_imm(b, x, 1),
                                                     nir_fsub_imm(b, 1, x))), 0.5);
   return s21m_near_zero(b, x, 0.25, k, 5, far);
}

/* Of x half turns: the reduction to a quarter turn is exact, so whole and half
 * values come out exact too.
 */
static inline nir_def *
s21m_within_turn(nir_builder *b, nir_def *x)
{
   return nir_fsub(b, x, nir_fmul_imm(b, nir_fround_even(b, nir_fmul_imm(b, x, 0.5)), 2));
}

static inline nir_def *
s21m_sinpi(nir_builder *b, nir_def *x)
{
   nir_def *t = s21m_within_turn(b, x);
   nir_def *mirrored = s21m_copysign(b, nir_fsub_imm(b, 1, nir_fabs(b, t)), t);
   nir_def *past = nir_flt(b, s21m_like(b, x, 0.5), nir_fabs(b, t));
   return nir_fsin(b, nir_fmul_imm(b, nir_bcsel(b, past, mirrored, t), M_PI));
}

static inline nir_def *
s21m_cospi(nir_builder *b, nir_def *x)
{
   nir_def *t = nir_fabs(b, s21m_within_turn(b, x));
   return nir_fsin(b, nir_fmul_imm(b, nir_fsub_imm(b, 0.5, t), M_PI));
}

struct s21m_field {
   uint8_t offset, bits;
};

static inline nir_def *
s21m_unpack(nir_builder *b, nir_def *word, const struct s21m_field *f, unsigned n, bool is_signed)
{
   nir_def *lane[4];
   word = nir_u2u32(b, word);
   for (unsigned i = 0; i < n; i++) {
      nir_def *top = nir_ishl_imm(b, word, 32 - f[i].offset - f[i].bits);
      nir_def *x = is_signed ? nir_i2f32(b, nir_ishr_imm(b, top, 32 - f[i].bits))
                             : nir_u2f32(b, nir_ushr_imm(b, top, 32 - f[i].bits));
      x = nir_fdiv_imm(b, x, (1u << (f[i].bits - is_signed)) - 1);
      lane[i] = is_signed ? nir_fmax(b, x, nir_imm_float(b, -1)) : x;
   }
   return nir_vec(b, lane, n);
}

/* The original converts first and lets the hardware's f2i saturate; clamped as a
 * float here, because NIR leaves an out-of-range f2i undefined. fmax before fmin
 * takes a NaN to the low end.
 */
static inline nir_def *
s21m_pack(nir_builder *b, nir_def *x, const struct s21m_field *f, unsigned n, bool is_signed)
{
   nir_def *word = nir_imm_int(b, 0);
   x = nir_f2f32(b, x);
   for (unsigned i = 0; i < n; i++) {
      const int most = (1 << (f[i].bits - is_signed)) - 1;
      nir_def *v = nir_fmax(b, nir_channel(b, x, i), nir_imm_float(b, is_signed ? -1 : 0));
      v = nir_fmul_imm(b, nir_fmin(b, v, nir_imm_float(b, 1)), most);
      v = nir_iand_imm(b, nir_f2i32(b, nir_fround_even(b, v)), (1u << f[i].bits) - 1);
      word = nir_ior(b, word, nir_ishl_imm(b, v, f[i].offset));
   }
   return word;
}

/* alpha is linear */
static inline nir_def *
s21m_srgb(nir_builder *b, nir_def *x, bool to_srgb)
{
   nir_def *rgb = nir_trim_vector(b, x, 3);
   rgb = to_srgb ? nir_format_linear_to_srgb(b, rgb) : nir_format_srgb_to_linear(b, rgb);
   return nir_vec4(b, nir_channel(b, rgb, 0), nir_channel(b, rgb, 1), nir_channel(b, rgb, 2),
                   nir_channel(b, x, 3));
}

static inline nir_def *
s21m_mad_sat(nir_builder *b, nir_def **a, bool is_signed)
{
   const unsigned size = a[0]->bit_size;
   nir_def *w[3];
   for (unsigned i = 0; i < 3; i++)
      w[i] = is_signed ? nir_i2i64(b, a[i]) : nir_u2u64(b, a[i]);
   nir_def *sum = nir_iadd(b, nir_imul(b, w[0], w[1]), w[2]);
   const uint64_t most = ~0ull >> (64 - size + is_signed);
   if (is_signed)
      sum = nir_imin(b, nir_imax(b, sum, nir_imm_int64(b, -(int64_t)most - 1)),
                     nir_imm_int64(b, most));
   else
      sum = nir_umin(b, sum, nir_imm_int64(b, most));
   return nir_u2uN(b, sum, size);
}

/* What is asked: OP without "fast_", SUB the name's second part ("" if none) and
 * SUB2 its third, the type of the result, and the operands. How many operands OP
 * takes, or 0 when it is not one of these.
 */
static inline unsigned
s21_air_math_args(const char *op, const char *sub, const char *sub2)
{
   static const struct { const char *name; uint8_t args; } known[] = {
      { "sinpi", 1 }, { "cospi", 1 }, { "tanpi", 1 }, { "asinh", 1 }, { "acosh", 1 },
      { "atanh", 1 }, { "fdim", 2 }, { "copysign", 2 }, { "fmin3", 3 }, { "fmax3", 3 },
      { "fmedian3", 3 }, { "min3", 3 }, { "max3", 3 }, { "median3", 3 }, { "hadd", 2 },
      { "rhadd", 2 }, { "mad_hi", 3 }, { "mad_sat", 3 }, { "mul24", 2 }, { "mad24", 3 },
      { "simd_product", 1 }, { "simd_min", 1 }, { "simd_max", 1 }, { "simd_and", 1 },
      { "simd_or", 1 }, { "simd_xor", 1 }, { "simd_prefix_exclusive_sum", 1 },
      { "simd_prefix_inclusive_sum", 1 }, { "simd_prefix_exclusive_product", 1 },
      { "simd_prefix_inclusive_product", 1 },
   };
   for (unsigned i = 0; i < ARRAY_SIZE(known); i++)
      if (!strcmp(op, known[i].name))
         return known[i].args;

   const bool pack = !strcmp(op, "pack"), unpack = !strcmp(op, "unpack");
   if (!pack && !unpack)
      return 0;
   const bool un = !strcmp(sub, "unorm"), sn = !strcmp(sub, "snorm");
   if ((un || sn) && !strcmp(sub2, "rgb10a2"))
      return 1;
   if (un && (!strcmp(sub2, "rgb565") || !strcmp(sub2, "rg11b10f") || !strcmp(sub2, "rgb9e5")))
      return 1;
   if (!strcmp(sub, "unorm4x8") && !strcmp(sub2, "srgb"))
      return 1;
   /* air_intrinsics.c has unpack.unorm4x8 and the four plain packs */
   return unpack && (!strcmp(sub, "snorm4x8") || !strcmp(sub, "unorm2x16") ||
                     !strcmp(sub, "snorm2x16")) ? 1 : 0;
}

/* The result; NULL when the operands have a width this cannot do. */
static inline nir_def *
s21_air_math(nir_builder *b, const char *op, const char *sub, const char *sub2, nir_def **a,
             bool is_float, bool is_signed, unsigned dest_bits)
{
   static const struct s21m_field
      bytes4[] = { { 0, 8 }, { 8, 8 }, { 16, 8 }, { 24, 8 } },
      words2[] = { { 0, 16 }, { 16, 16 } },
      tens[] = { { 0, 10 }, { 10, 10 }, { 20, 10 }, { 30, 2 } },
      r5g6b5[] = { { 0, 5 }, { 5, 6 }, { 11, 5 } };
   nir_def *x = a[0];

   if (!strcmp(op, "sinpi"))
      return s21m_sinpi(b, x);
   if (!strcmp(op, "cospi"))
      return s21m_cospi(b, x);
   if (!strcmp(op, "tanpi"))
      return nir_fdiv(b, s21m_sinpi(b, x), s21m_cospi(b, x));
   if (!strcmp(op, "asinh"))
      return s21m_asinh(b, x);
   if (!strcmp(op, "acosh"))
      return s21m_ln(b, nir_fadd(b, x, nir_fsqrt(b, nir_fmul(b, nir_fadd_imm(b, x, -1),
                                                            nir_fadd_imm(b, x, 1)))));
   if (!strcmp(op, "atanh"))
      return s21m_atanh(b, x);
   if (!strcmp(op, "fdim"))
      return nir_fmax(b, nir_fsub(b, x, a[1]), s21m_like(b, x, 0));
   if (!strcmp(op, "copysign"))
      return s21m_copysign(b, x, a[1]);

   const char *three = op[0] == 'f' ? op + 1 : op;
   const bool f3 = is_float || op[0] == 'f';
   if (!strcmp(three, "min3") || !strcmp(three, "max3") || !strcmp(three, "median3")) {
      nir_op lo = f3 ? nir_op_fmin : is_signed ? nir_op_imin : nir_op_umin;
      nir_op hi = f3 ? nir_op_fmax : is_signed ? nir_op_imax : nir_op_umax;
#define LO(p, q) nir_build_alu2(b, lo, p, q)
#define HI(p, q) nir_build_alu2(b, hi, p, q)
      if (!strcmp(three, "min3"))
         return LO(LO(x, a[1]), a[2]);
      if (!strcmp(three, "max3"))
         return HI(HI(x, a[1]), a[2]);
      return HI(LO(HI(x, a[1]), a[2]), LO(x, a[1]));
#undef LO
#undef HI
   }

   /* written out: Bifrost's compiler has no opcode for the halving additions */
   if (!strcmp(op, "hadd") || !strcmp(op, "rhadd")) {
      nir_def *half = is_signed ? nir_ishr_imm(b, nir_ixor(b, x, a[1]), 1)
                                : nir_ushr_imm(b, nir_ixor(b, x, a[1]), 1);
      return op[0] == 'h' ? nir_iadd(b, nir_iand(b, x, a[1]), half)
                          : nir_isub(b, nir_ior(b, x, a[1]), half);
   }
   if (!strcmp(op, "mad_hi"))
      return nir_iadd(b, is_signed ? nir_imul_high(b, x, a[1]) : nir_umul_high(b, x, a[1]), a[2]);
   if (!strcmp(op, "mad_sat"))
      return x->bit_size > 32 ? NULL : s21m_mad_sat(b, a, is_signed);
   if (!strcmp(op, "mul24"))
      return nir_imul(b, x, a[1]);
   if (!strcmp(op, "mad24"))
      return nir_iadd(b, nir_imul(b, x, a[1]), a[2]);

   if (!strncmp(op, "simd_", 5)) {
      const char *what = op + 5;
      const bool ex = !strncmp(what, "prefix_exclusive_", 17);
      const bool in = !strncmp(what, "prefix_inclusive_", 17);
      if (ex || in)
         what += 17;
      nir_op r = !strcmp(what, "sum") ? (is_float ? nir_op_fadd : nir_op_iadd)
               : !strcmp(what, "product") ? (is_float ? nir_op_fmul : nir_op_imul)
               : !strcmp(what, "min") ? (is_float ? nir_op_fmin : is_signed ? nir_op_imin : nir_op_umin)
               : !strcmp(what, "max") ? (is_float ? nir_op_fmax : is_signed ? nir_op_imax : nir_op_umax)
               : !strcmp(what, "and") ? nir_op_iand
               : !strcmp(what, "or") ? nir_op_ior : nir_op_ixor;
      return ex ? nir_exclusive_scan(b, x, .reduction_op = r)
           : in ? nir_inclusive_scan(b, x, .reduction_op = r)
                : nir_reduce(b, x, .reduction_op = r);
   }

   if (!strcmp(op, "pack")) {
      x = nir_f2f32(b, x);
      nir_def *w = !strcmp(sub2, "srgb") ? s21m_pack(b, s21m_srgb(b, x, true), bytes4, 4, false)
                 : !strcmp(sub2, "rgb10a2") ? s21m_pack(b, x, tens, 4, sub[0] == 's')
                 : !strcmp(sub2, "rgb565") ? s21m_pack(b, x, r5g6b5, 3, false)
                 : !strcmp(sub2, "rg11b10f") ? nir_format_pack_11f11f10f(b, x)
                                             : nir_format_pack_r9g9b9e5(b, x);
      return nir_u2uN(b, w, dest_bits);
   }
   /* unpack */
   nir_def *v = !strcmp(sub2, "srgb") ? s21m_srgb(b, s21m_unpack(b, x, bytes4, 4, false), false)
              : !strcmp(sub2, "rgb10a2") ? s21m_unpack(b, x, tens, 4, sub[0] == 's')
              : !strcmp(sub2, "rgb565") ? s21m_unpack(b, x, r5g6b5, 3, false)
              : !strcmp(sub2, "rg11b10f") ? nir_format_unpack_11f11f10f(b, nir_u2u32(b, x))
              : !strcmp(sub2, "rgb9e5") ? nir_format_unpack_r9g9b9e5(b, nir_u2u32(b, x))
              : !strcmp(sub, "snorm4x8") ? s21m_unpack(b, x, bytes4, 4, true)
                                         : s21m_unpack(b, x, words2, 2, sub[0] == 's');
   return nir_f2fN(b, v, dest_bits);
}

#endif
