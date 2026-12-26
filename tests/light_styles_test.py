"""Color controls work without a lighting device, sensors or a GUI."""
import unittest

import light_styles as styles


RGB = ('#FF0000', '#00FF00', '#0000FF')


class LightStyles(unittest.TestCase):
    def test_gradient_cycles_smoothly(self):
        for i, color in enumerate(RGB):
            for cycle in (-2, 0, 1):
                self.assertEqual(styles.gradient(RGB, i/3 + cycle), color)
        self.assertEqual(styles.gradient(RGB, 1/6), '#808000')
        self.assertEqual(styles.gradient(RGB, 5/6), '#800080')
        for phase in (-1e-20, -0.001, 0.001, 0.999):
            self.assertEqual(styles.gradient(RGB, phase), RGB[0])

    def test_temperature_clamp_and_custom_ramp(self):
        for t, color in zip((40, 60, 80), ('#22CCFF', '#FFCE32', '#FF4038')):
            self.assertEqual(styles.temperature(styles.DEFAULT_COLORS, t, 40, 80), color)
        for t, color in ((0, RGB[0]), (50.5, '#808000'), (60.5, RGB[1]),
                         (70.5, '#008080'), (150, RGB[2])):
            self.assertEqual(styles.temperature(RGB, t, 40.5, 80.5), color)
        for low, high in ((40, 40), (60, 40), (False, 5), (0, 151), (0, float('nan'))):
            with self.assertRaises(ValueError):
                styles.temperature(RGB, 50, low, high)

    def test_breath_extremes_and_original_floor(self):
        for floor, color in ((0, '#000000'), (6, '#0F0F0F'), (100, '#FFFFFF')):
            self.assertEqual(styles.breath('#FFFFFF', 0.5, floor), color)
            self.assertEqual(styles.breath('#FFFFFF', 1, floor), '#FFFFFF')
        self.assertEqual(styles.breath('#FF0000', .25, 20), '#990000')

    def test_media_saturation(self):
        for value, color in ((0, '#808080'), (50, '#806040'),
                             (100, '#804000'), (200, '#804000')):
            self.assertEqual(styles.media('#804000', value), color)
        self.assertEqual(styles.media('#AA9988', 200), '#AA8866')
        self.assertEqual(styles.media('#ab9988', 100), '#AB9988')
        for gray in ('#000000', '#888888', '#FFFFFF'):
            self.assertEqual(styles.media(gray, 200), gray)

    def test_invalid_input(self):
        for bad in (None, True, '42', float('inf'), float('nan')):
            with self.assertRaises(ValueError):
                styles.gradient(RGB, bad)
            with self.assertRaises(ValueError):
                styles.temperature(RGB, bad, 40, 80)
        for bad in (-1, True, 100.5, 201):
            with self.assertRaises(ValueError):
                styles.breath(RGB[0], .5, bad)
            with self.assertRaises(ValueError):
                styles.media(RGB[0], bad)
        for bad in (None, 'ff0000', '#FF0000FF', '#123', '#ZZ0000'):
            with self.assertRaises(ValueError):
                styles.media(bad, 100)
            with self.assertRaises(ValueError):
                styles.gradient((*RGB[:2], bad), 0)
        for bad in (RGB[:2], RGB*2, 'rgb', None):
            with self.assertRaises(ValueError):
                styles.temperature(bad, 50, 40, 80)


if __name__ == '__main__':
    unittest.main()
