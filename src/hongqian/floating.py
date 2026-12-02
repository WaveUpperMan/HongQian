"""Binary64 helpers for the bounded decimal-digit input path.

This is deliberately not a full Java floating-string parser. The frontend must
prove parse_double's operand is a widget with the ASCII-digits input filter.
"""
import math
import re


def _shortest_decimal(value):
    # At least two significant digits select the nearest decimal for tiny
    # subnormals, rather than JS/Python's one-digit 5e-324 representation.
    for precision in range(1, 17):
        candidate = format(value, f'.{precision}e')
        if float(candidate) == value:
            break
    coefficient, exponent = candidate.split('e')
    digits = coefficient.replace('.', '').rstrip('0')
    return digits, int(exponent)


def double_string(value):
    if math.isnan(value):
        return 'NaN'
    if math.isinf(value):
        return '-Infinity' if value < 0 else 'Infinity'
    if value == 0:
        return '-0.0' if math.copysign(1, value) < 0 else '0.0'
    negative = value < 0
    digits, exponent = _shortest_decimal(abs(value))
    sign = '-' if negative else ''
    if exponent < -3 or exponent >= 7:
        return sign + digits[0] + '.' + (digits[1:] or '0') + 'E' + str(exponent)
    point = exponent + 1
    if point <= 0:
        return sign + '0.' + '0' * (-point) + digits
    if point >= len(digits):
        return sign + digits + '0' * (point - len(digits)) + '.0'
    return sign + digits[:point] + '.' + digits[point:]


def format_fixed(value, decimals):
    """Match bounded Java String.format(Locale.US, '%.Nf', value) for N in 0..6."""
    if not isinstance(decimals, int) or isinstance(decimals, bool) or not 0 <= decimals <= 6:
        raise ValueError('decimals must be an int in 0..6')
    if math.isnan(value):
        return 'NaN'
    if math.isinf(value):
        return '-Infinity' if value < 0 else 'Infinity'
    negative = math.copysign(1, value) < 0
    sign = '-' if negative else ''
    if value == 0:
        return sign + ('0' if decimals == 0 else '0.' + '0' * decimals)
    digits, exponent = _shortest_decimal(abs(value))
    # Value is (0.digits) * 10^(exponent + 1); shift by decimals so integer rounding applies.
    keep = exponent + 1 + decimals
    if keep < 0:
        rounded = '0'
    elif keep == 0:
        rounded = '1' if int(digits[0]) >= 5 else '0'
    elif keep >= len(digits):
        rounded = digits + '0' * (keep - len(digits))
    else:
        head = digits[:keep]
        if int(digits[keep]) >= 5:
            rounded = str(int(head) + 1)
            if len(rounded) < keep:
                rounded = '0' * (keep - len(rounded)) + rounded
        else:
            rounded = head
    if decimals == 0:
        return sign + (rounded.lstrip('0') or '0')
    if len(rounded) <= decimals:
        rounded = '0' * (decimals + 1 - len(rounded)) + rounded
    int_part = rounded[:-decimals].lstrip('0') or '0'
    frac_part = rounded[-decimals:]
    return sign + int_part + '.' + frac_part


def double_to_int32(value):
    """Java JLS 5.1.3 narrowing double -> int."""
    if math.isnan(value):
        return 0
    if value >= 2147483647.0:
        return 2147483647
    if value <= -2147483648.0:
        return -2147483648
    return int(math.trunc(value))


def double_to_int64(value):
    """Java JLS 5.1.3 narrowing double -> long."""
    if math.isnan(value):
        return 0
    if value >= 9223372036854775808.0:
        return 9223372036854775807
    if value <= -9223372036854775808.0:
        return -9223372036854775808
    return int(math.trunc(value))


def parse_digit_double(value, error_type=ValueError):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]+', value):
        raise error_type('Java NumberFormatException: empty/non-digit numeric input')
    return float(value)


def double_divide(left, right):
    if right == 0:
        if left == 0 or math.isnan(left):
            return math.nan
        sign = math.copysign(1, left) * math.copysign(1, right)
        return math.copysign(math.inf, sign)
    return left / right


ARKTS_DOUBLE = '''class JavaDouble {
  static parseDigits(value: string): number {
    if (value.length === 0 || /[^0-9]/.test(value)) { throw new Error('Java NumberFormatException'); }
    return Number(value);
  }
  static text(value: number): string {
    if (Number.isNaN(value)) { return 'NaN'; }
    if (!Number.isFinite(value)) { return value < 0 ? '-Infinity' : 'Infinity'; }
    if (value === 0) { return 1 / value < 0 ? '-0.0' : '0.0'; }
    const sign: string = value < 0 ? '-' : '';
    const magnitude: number = Math.abs(value);
    let candidate: string = '';
    for (let precision: number = 1; precision <= 16; precision++) {
      candidate = magnitude.toExponential(precision);
      if (Number(candidate) === magnitude) { break; }
    }
    const parts: string[] = candidate.split('e');
    const digits: string = parts[0].replace('.', '').replace(/0+$/, '');
    const exponent: number = Number(parts[1]);
    if (exponent < -3 || exponent >= 7) {
      return sign + digits.charAt(0) + '.' + (digits.substring(1) || '0') + 'E' + String(exponent);
    }
    const point: number = exponent + 1;
    if (point <= 0) { return sign + '0.' + '0'.repeat(-point) + digits; }
    if (point >= digits.length) { return sign + digits + '0'.repeat(point - digits.length) + '.0'; }
    return sign + digits.substring(0, point) + '.' + digits.substring(point);
  }
  static formatFixed(value: number, decimals: number): string {
    if (Number.isNaN(value)) { return 'NaN'; }
    if (!Number.isFinite(value)) { return value < 0 ? '-Infinity' : 'Infinity'; }
    const negative: boolean = value < 0 || (value === 0 && 1 / value < 0);
    const sign: string = negative ? '-' : '';
    if (value === 0) { return sign + (decimals === 0 ? '0' : '0.' + '0'.repeat(decimals)); }
    const magnitude: number = Math.abs(value);
    let candidate: string = '';
    for (let precision: number = 1; precision <= 16; precision++) {
      candidate = magnitude.toExponential(precision);
      if (Number(candidate) === magnitude) { break; }
    }
    const parts: string[] = candidate.split('e');
    const digits: string = parts[0].replace('.', '').replace(/0+$/, '');
    const exponent: number = Number(parts[1]);
    const keep: number = exponent + 1 + decimals;
    let rounded: string = '';
    if (keep < 0) {
      rounded = '0';
    } else if (keep === 0) {
      rounded = digits.charCodeAt(0) >= 53 ? '1' : '0';
    } else if (keep >= digits.length) {
      rounded = digits + '0'.repeat(keep - digits.length);
    } else {
      const head: string = digits.substring(0, keep);
      if (digits.charCodeAt(keep) >= 53) {
        let carry: number = 1;
        let out: string = '';
        for (let idx: number = head.length - 1; idx >= 0; idx--) {
          const sum: number = (head.charCodeAt(idx) - 48) + carry;
          if (sum >= 10) {
            out = String(sum - 10) + out;
            carry = 1;
          } else {
            out = String(sum) + out;
            carry = 0;
          }
        }
        rounded = carry > 0 ? '1' + out : out;
      } else {
        rounded = head;
      }
    }
    if (decimals === 0) {
      const trimmed: string = rounded.replace(/^0+/, '');
      return sign + (trimmed.length > 0 ? trimmed : '0');
    }
    if (rounded.length <= decimals) {
      rounded = '0'.repeat(decimals + 1 - rounded.length) + rounded;
    }
    const intRaw: string = rounded.substring(0, rounded.length - decimals).replace(/^0+/, '');
    const intPart: string = intRaw.length > 0 ? intRaw : '0';
    const fracPart: string = rounded.substring(rounded.length - decimals);
    return sign + intPart + '.' + fracPart;
  }
  static toInt32(value: number): number {
    if (Number.isNaN(value)) { return 0; }
    if (value >= 2147483647) { return 2147483647; }
    if (value <= -2147483648) { return -2147483648; }
    return Math.trunc(value) | 0;
  }
}
'''
