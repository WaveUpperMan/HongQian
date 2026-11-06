"""Binary64 helpers for the bounded decimal-digit input path.

This is deliberately not a full Java floating-string parser. The frontend must
prove parse_double's operand is a widget with the ASCII-digits input filter.
"""
import math
import re


def double_string(value):
    if math.isnan(value):
        return 'NaN'
    if math.isinf(value):
        return '-Infinity' if value < 0 else 'Infinity'
    if value == 0:
        return '-0.0' if math.copysign(1, value) < 0 else '0.0'
    negative = value < 0
    value = abs(value)
    # At least two significant digits select the nearest decimal for tiny
    # subnormals, rather than JS/Python's one-digit 5e-324 representation.
    for precision in range(1, 17):
        candidate = format(value, f'.{precision}e')
        if float(candidate) == value:
            break
    coefficient, exponent = candidate.split('e')
    digits = coefficient.replace('.', '').rstrip('0')
    exponent = int(exponent)
    sign = '-' if negative else ''
    if exponent < -3 or exponent >= 7:
        return sign + digits[0] + '.' + (digits[1:] or '0') + 'E' + str(exponent)
    point = exponent + 1
    if point <= 0:
        return sign + '0.' + '0' * (-point) + digits
    if point >= len(digits):
        return sign + digits + '0' * (point - len(digits)) + '.0'
    return sign + digits[:point] + '.' + digits[point:]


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
}
'''
