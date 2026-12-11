import importlib.util
import colorsys
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "cube_colors", Path(__file__).resolve().parents[1] / "cube_colors.py"
)
cube_colors = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"jpeg": types.ModuleType("jpeg")}):
    spec.loader.exec_module(cube_colors)


class RecognitionTests(unittest.TestCase):
    def test_pink_cast_white_balances_warm_capture(self):
        width, height = 155, 145
        colors = [
            [(254, 152, 164), (255, 88, 68), (223, 31, 40)],
            [(254, 94, 69), (255, 175, 77), (225, 151, 75)],
            [(75, 44, 127), (248, 162, 76), (83, 96, 18)],
        ]
        rgb = bytearray([150, 55, 50] * width * height)
        for row in range(3):
            for col in range(3):
                for y in range(4 + row * 46, 4 + row * 46 + 42):
                    for x in range(4 + col * 50, 4 + col * 50 + 46):
                        index = (y * width + x) * 3
                        rgb[index:index + 3] = bytes(colors[row][col])
        self.assertEqual(cube_colors.recognize_rgb(rgb, width, height), [
            ["W", "O", "R"], ["O", "Y", "Y"], ["B", "Y", "G"],
        ])
        for i in range(0, len(rgb), 3):
            hue, saturation, value = colorsys.rgb_to_hsv(*(v / 255 for v in rgb[i:i + 3]))
            rgb[i:i + 3] = bytes(round(v * 255) for v in
                                 colorsys.hsv_to_rgb(hue, min(1, saturation * 1.25), value))
        self.assertEqual(cube_colors.recognize_rgb(rgb, width, height, saturation_boost=1.25), [
            ["W", "O", "R"], ["O", "Y", "Y"], ["B", "Y", "G"],
        ])

    def test_saturated_face_without_white_is_not_white_balanced(self):
        colors = [
            [(255, 160, 130), (50, 180, 60), (230, 210, 80)],
            [(50, 180, 60), (200, 50, 55), (230, 210, 80)],
            [(255, 160, 130), (35, 65, 180), (50, 180, 60)],
        ]
        width = height = 90
        rgb = bytearray([30, 30, 30] * width * height)
        for y in range(9, 81):
            for x in range(9, 81):
                index = (y * width + x) * 3
                rgb[index:index + 3] = bytes(colors[(y - 9) // 24][(x - 9) // 24])
        self.assertEqual(cube_colors.recognize_rgb(rgb, width, height), [
            ["O", "G", "Y"], ["G", "R", "Y"], ["O", "B", "G"],
        ])

    def test_face_connected_to_coloured_background(self):
        width, height = 160, 156
        colors = [
            [(255, 195, 242), (255, 115, 93), (254, 62, 81)],
            [(254, 120, 91), (255, 213, 99), (254, 190, 97)],
            [(89, 59, 178), (254, 191, 95), (107, 131, 42)],
        ]
        rgb = bytearray([150, 55, 50] * width * height)
        for row in range(3):
            for col in range(3):
                for y in range(5 + row * 49, 5 + row * 49 + 44):
                    for x in range(5 + col * 50, 5 + col * 50 + 45):
                        index = (y * width + x) * 3
                        rgb[index:index + 3] = bytes(colors[row][col])
        self.assertEqual(cube_colors.recognize_rgb(rgb, width, height), [
            ["W", "O", "R"], ["O", "Y", "Y"], ["B", "Y", "G"],
        ])

    def test_saturated_face_touching_all_edges(self):
        width = height = 78
        colors = [
            [(191, 72, 82), (49, 174, 96), (184, 233, 158)],
            [(183, 210, 220), (200, 77, 85), (158, 208, 129)],
            [(217, 124, 100), (189, 59, 69), (139, 171, 179)],
        ]
        rgb = bytearray([30, 30, 30] * width * height)
        for y in range(15, 63):
            for x in range(15, 63):
                index = (y * width + x) * 3
                rgb[index:index + 3] = bytes(colors[(y - 15) // 16][(x - 15) // 16])
        for x in range(width):
            index = (31 * width + x) * 3
            rgb[index:index + 3] = bytes((200, 77, 85))
        for y in range(height):
            index = (y * width + 31) * 3
            rgb[index:index + 3] = bytes((200, 77, 85))
        self.assertEqual(cube_colors.recognize_rgb(rgb, width, height), [
            ["R", "G", "Y"], ["W", "R", "Y"], ["O", "R", "W"],
        ])

    def test_perspective_face_with_background(self):
        width, height = 150, 150
        colors = [
            [(168, 196, 220), (213, 131, 125), (152, 77, 106)],
            [(221, 128, 122), (181, 217, 137), (153, 199, 137)],
            [(21, 62, 152), (164, 186, 122), (11, 127, 64)],
        ]
        rgb = bytearray([30, 30, 30] * width * height)
        for y in range(20, 130):
            v = (y - 20) / 110
            left = 25 * (1 - v) + 10 * v
            right = 120 * (1 - v) + 140 * v
            for x in range(int(left), int(right)):
                u = (x - left) / (right - left)
                if 0 <= u < 1 and (u * 3) % 1 > 0.06 and (v * 3) % 1 > 0.06:
                    pixel = (y * width + x) * 3
                    rgb[pixel:pixel + 3] = bytes(colors[int(v * 3)][int(u * 3)])
        self.assertEqual(cube_colors.recognize_rgb(rgb, width, height), [
            ["W", "O", "R"], ["O", "Y", "Y"], ["B", "Y", "G"],
        ])

    def test_invalid_or_empty_image_reports_failure(self):
        with self.assertRaises(ValueError):
            cube_colors.recognize_rgb(b"", 30, 30)
        with self.assertRaises(ValueError):
            cube_colors.recognize_rgb(bytes(30 * 30 * 3), 30, 30)
        with self.assertRaises(ValueError):
            cube_colors.recognize_rgb(bytes([220, 220, 220] * 30 * 30), 30, 30)
        with self.assertRaises(ValueError):
            cube_colors.recognize_rgb(bytes([150, 55, 50] * 30 * 30), 30, 30)


if __name__ == "__main__":
    unittest.main()
