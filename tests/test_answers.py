# Copyright (C) 2026 SAKIΞ (https://sakie.me)
# SPDX-License-Identifier: GPL-3.0-only
# Additional terms (credits, name of modified versions): see NOTICE
"""Test the calculator."""
import unittest

import sandbox  # noqa: F401

import answers


class Powers(unittest.TestCase):
    def test_powers_within_the_limit_are_answered(self):
        self.assertEqual(answers.calculate("2^64"), ("18446744073709551616", False))
        self.assertEqual(answers.calculate("1.01^100"), ("2.70481382942153", True))
        self.assertEqual(answers.calculate("1.0000001^100000000")[1], True)

    def test_powers_beyond_it_are_refused_at_once(self):
        for text in ("9^9^9", "9^9^9^9", "(9^300)^300", "0.5^100000", "10^41", "0^-1", "(-8)^0.5"):
            self.assertIsNone(answers.calculate(text), text)

    def test_common_powers_stay_the_same(self):
        for text, result in (("2^10", "1024"), ("2^-1", "0.5"), ("10^40", "1" + "0" * 40), ("(-2)^3", "-8"), ("0^0", "1")):
            self.assertEqual(answers.calculate(text), (result, False), text)


class PiSign(unittest.TestCase):
    def test_the_sign_is_read_like_the_word(self):
        self.assertEqual(answers.calculate("2*\u03c0"), answers.calculate("2*pi"))
        self.assertEqual(answers.calculate("=\u03c0"), answers.calculate("=pi"))
        self.assertIsNotNone(answers.calculate("2*\u03c0"))
