import importlib.util
import json
import sys
import types
import unittest
from unittest.mock import MagicMock, mock_open, patch
from pathlib import Path


def load_server():
    camera = types.ModuleType("camera")
    camera.Camera = MagicMock()
    camera.GrabMode = types.SimpleNamespace(WHEN_EMPTY=0)
    camera.PixelFormat = types.SimpleNamespace(JPEG=0)
    camera.FrameSize = types.SimpleNamespace(QVGA=0)
    camera.GainCeiling = object
    machine = types.ModuleType("machine")
    machine.Pin = MagicMock()
    machine.Pin.OUT = 1
    machine.PWM = MagicMock()
    machine.SoftI2C = MagicMock()
    servo = types.ModuleType("servo")
    servo.Servos = MagicMock()
    modules = {
        "camera": camera,
        "machine": machine,
        "servo": servo,
        "network": types.ModuleType("network"),
        "jpeg": types.ModuleType("jpeg"),
        "ujson": json,
        "cube_colors": types.ModuleType("cube_colors"),
    }
    spec = importlib.util.spec_from_file_location(
        "takepic", Path(__file__).resolve().parents[1] / "TakePic.py"
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.module = load_server()
        self.server = self.module.CameraWebServer("ssid", "password")

    def test_left_gripper_uses_test_servo_wiring(self):
        self.module.SoftI2C.assert_called_once_with(
            self.module.Pin(15), self.module.Pin(14)
        )
        self.module.Servos.assert_called_once_with(
            self.module.SoftI2C.return_value
        )

    def test_gripper_requests_use_expected_channels_and_positions(self):
        commands = (
            ("left", "open", 4, 20),
            ("left", "close", 4, 0),
            ("left", "rotate-left", 0, 0),
            ("left", "rotate-right", 0, 90),
            ("right", "open", 12, 20),
            ("right", "close", 12, 0),
            ("right", "rotate-left", 8, 0),
            ("right", "rotate-right", 8, 90),
        )
        for side, action, index, degrees in commands:
            with self.subTest(side=side, action=action):
                client = MagicMock()
                client.recv.return_value = (
                    f"GET /gripper?side={side}&action={action} "
                    "HTTP/1.1\r\n\r\n".encode()
                )
                self.server.handle_request(client)
                self.module.grippers.position.assert_called_with(index, degrees)
                client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

    def test_gripper_rejects_unknown_commands(self):
        client = MagicMock()
        client.recv.return_value = (
            b"GET /gripper?side=middle&action=open HTTP/1.1\r\n\r\n"
        )
        self.server.handle_request(client)
        self.module.grippers.position.assert_not_called()
        client.send.assert_any_call("HTTP/1.1 400 Bad Request\r\n")

    def test_generic_firmware_receives_ai_thinker_pinout(self):
        self.module.Camera.assert_called_once_with(
            data_pins=[5, 18, 19, 21, 36, 39, 34, 35],
            vsync_pin=25,
            href_pin=23,
            sda_pin=26,
            scl_pin=27,
            pclk_pin=22,
            xclk_pin=0,
            xclk_freq=20000000,
            powerdown_pin=32,
            reset_pin=-1,
            pixel_format=self.module.PixelFormat.JPEG,
            frame_size=self.module.FrameSize.QVGA,
            jpeg_quality=90,
            fb_count=1,
            grab_mode=self.module.GrabMode.WHEN_EMPTY,
        )

    def test_request_applies_settings_before_capturing_fresh_frame(self):
        snapshots = []

        def capture():
            snapshots.append((
                self.module.cam.quality, self.module.cam.brightness,
                self.module.cam.contrast, self.module.cam.saturation,
            ))
            return b"old" if len(snapshots) == 1 else b"new"

        self.module.cam.capture.side_effect = capture
        client = MagicMock()
        client.recv.return_value = (
            b"GET /capture?quality=100&brightness=-2&contrast=2"
            b"&saturation=-1&flash=1&flash_level=20 HTTP/1.1\r\n\r\n"
        )
        with patch("builtins.open", mock_open()) as opened, patch.object(self.module.time, "sleep"):
            self.server.handle_request(client)

        self.assertEqual(snapshots, [(100, -2, 2, -1)] * 2)
        self.assertEqual(self.server.image_data, b"new")
        opened().write.assert_called_once_with(b"new")
        self.module.flash.duty_u16.assert_any_call(13107)
        self.assertEqual(self.module.flash.duty_u16.call_args.args, (0,))
        client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

    def test_capture_request_defaults(self):
        self.module.cam.capture.return_value = b"image"
        client = MagicMock()
        client.recv.return_value = b"GET /capture HTTP/1.1\r\n\r\n"
        with patch("builtins.open", mock_open()), patch.object(self.module.time, "sleep"):
            self.server.handle_request(client)
        self.assertEqual(
            (self.module.cam.quality, self.module.cam.brightness,
             self.module.cam.contrast, self.module.cam.saturation),
            (90, 0, 2, 2),
        )
        self.assertEqual(self.module.cam.wb_mode, 2)
        self.module.flash.duty_u16.assert_any_call(1310)
        self.module.flash.duty_u16.assert_called_with(0)
        client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

    def test_exposure_and_white_balance_reach_camera(self):
        snapshots = []

        def capture():
            cam = self.module.cam
            snapshots.append((cam.exposure_ctrl, cam.aec_value, cam.whitebal,
                              cam.awb_gain, cam.wb_mode))
            return b"image"

        self.module.cam.capture.side_effect = capture
        client = MagicMock()
        client.recv.return_value = (
            b"GET /capture?exposure=1200&white_balance=4"
            b"&flash=0 HTTP/1.1\r\n\r\n"
        )
        with patch("builtins.open", mock_open()):
            self.server.handle_request(client)
        self.assertEqual(snapshots, [(False, 1200, True, True, 4)] * 2)
        client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

        client.reset_mock()
        client.recv.return_value = (
            b"GET /capture?exposure=auto&white_balance=0"
            b"&flash=0 HTTP/1.1\r\n\r\n"
        )
        with patch("builtins.open", mock_open()):
            self.server.handle_request(client)
        self.assertEqual(snapshots[-1], (True, 1200, True, True, 0))
        client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

        client.reset_mock()
        client.recv.return_value = b"GET /capture?exposure=0&flash=0 HTTP/1.1\r\n\r\n"
        with patch("builtins.open", mock_open()):
            self.server.handle_request(client)
        self.assertEqual(snapshots[-1][:2], (False, 0))
        client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

    def test_invalid_new_settings_are_rejected_before_capture(self):
        for query in ("exposure=-1", "exposure=1201", "exposure=invalid",
                      "white_balance=-1", "white_balance=5"):
            with self.subTest(query=query):
                client = MagicMock()
                client.recv.return_value = ("GET /capture?" + query + " HTTP/1.1\r\n\r\n").encode()
                self.server.handle_request(client)
                client.send.assert_any_call("HTTP/1.1 500 Internal Server Error\r\n")
        self.module.cam.capture.assert_not_called()

    def test_capture_preserves_existing_gain_settings(self):
        cam = self.module.cam
        cam.exposure_ctrl = False
        cam.aec_value = 123
        cam.wb_mode = 1
        cam.gain_ctrl = False
        cam.gainceiling = 3
        cam.capture.return_value = b"image"
        client = MagicMock()
        client.recv.return_value = b"GET /capture?flash=0 HTTP/1.1\r\n\r\n"
        with patch("builtins.open", mock_open()):
            self.server.handle_request(client)
        self.assertEqual((cam.exposure_ctrl, cam.aec_value, cam.wb_mode,
                          cam.gain_ctrl, cam.gainceiling),
                         (False, 123, 2, False, 3))
        client.send.assert_any_call("HTTP/1.1 200 OK\r\n")

    def test_invalid_settings_and_capture_failure_report_error(self):
        for query in ("quality=101", "quality=0"):
            with self.subTest(query=query):
                client = MagicMock()
                client.recv.return_value = ("GET /capture?" + query + " HTTP/1.1\r\n\r\n").encode()
                self.module.cam.capture.return_value = None
                self.server.handle_request(client)
                client.send.assert_any_call("HTTP/1.1 500 Internal Server Error\r\n")
        self.module.flash.duty_u16.assert_called_with(0)

    def test_flash_off_and_invalid_level(self):
        self.module.cam.capture.return_value = b"image"
        with patch("builtins.open", mock_open()):
            self.server.capture_image(use_flash=False, flash_level=50)
        self.module.flash.duty_u16.assert_called_once_with(0)

        with self.assertRaises(ValueError):
            self.server.capture_image(flash_level=101)

    def test_flash_is_off_after_capture_failure(self):
        self.module.cam.capture.side_effect = OSError("camera failed")
        with patch.object(self.module.time, "sleep"):
            with self.assertRaises(OSError):
                self.server.capture_image(flash_level=50)
        self.assertEqual(
            [call.args[0] for call in self.module.flash.duty_u16.call_args_list],
            [32767, 0],
        )

    def test_sensor_setting_failure_is_reported(self):
        class CameraWithUnsupportedSetting:
            @property
            def quality(self):
                return 90

            @quality.setter
            def quality(self, value):
                raise ValueError("Invalid setting for quality")

        self.module.cam = CameraWithUnsupportedSetting()
        client = MagicMock()
        client.recv.return_value = b"GET /capture?quality=80 HTTP/1.1\r\n\r\n"
        self.server.handle_request(client)
        client.send.assert_any_call("HTTP/1.1 500 Internal Server Error\r\n")
        client.send.assert_any_call("Invalid setting for quality")

    def test_unsupported_new_sensor_setting_is_reported(self):
        class CameraWithUnsupportedWhiteBalance:
            @property
            def wb_mode(self):
                return 0

            @wb_mode.setter
            def wb_mode(self, value):
                raise ValueError("Invalid setting for wb_mode")

        self.module.cam = CameraWithUnsupportedWhiteBalance()
        client = MagicMock()
        client.recv.return_value = b"GET /capture?white_balance=2 HTTP/1.1\r\n\r\n"
        self.server.handle_request(client)
        client.send.assert_any_call("HTTP/1.1 500 Internal Server Error\r\n")
        client.send.assert_any_call("Invalid setting for wb_mode")

    def test_crop_uses_bundled_jpeg_api(self):
        class Decoder:
            def __init__(self, *, pixel_format):
                self.pixel_format = pixel_format

            def get_img_info(self, data):
                return (2, 2)

            def decode(self, data):
                return bytes([12, 12, 12, 128, 96, 64, 255, 0, 0, 40, 70, 100])

        class Encoder:
            def __init__(self, *, height, width, pixel_format, quality):
                if (height, width, pixel_format, quality) != (2, 2, "RGB888", 90):
                    raise ValueError("Unexpected encoder settings")

            def encode(self, data):
                return bytes(data)

        self.module.jpeg.Decoder = Decoder
        self.module.jpeg.Encoder = Encoder
        self.server.image_data = b"jpeg"
        self.assertTrue(self.server.crop_image(0, 0, 2, 2))
        self.assertEqual(self.server.cropped_data,
                         bytes([12, 12, 12, 128, 88, 48, 255, 0, 0, 25, 62, 100]))
        self.assertEqual(self.server.image_data, b"jpeg")

    def test_image_response_handles_partial_socket_writes(self):
        class PartialClient:
            def __init__(self):
                self.data = bytearray()

            def recv(self, size):
                return b"GET /image HTTP/1.1\r\n\r\n"

            def send(self, data):
                if isinstance(data, str):
                    data = data.encode()
                chunk = data[:7]
                self.data.extend(chunk)
                return len(chunk)

            def sendall(self, data):
                while data:
                    data = data[self.send(data):]

            def close(self):
                pass

        self.server.image_data = b"\xff\xd8" + b"image data" * 10 + b"\xff\xd9"
        client = PartialClient()
        self.server.handle_request(client)
        headers, body = bytes(client.data).split(b"\r\n\r\n", 1)
        self.assertIn(b"Content-Length: 104", headers)
        self.assertEqual(body, self.server.image_data)

    def test_cropped_preview_sends_and_saves_the_complete_image(self):
        image = b"enhanced" * 200
        self.server.cropped_data = image
        client = MagicMock()
        client.recv.return_value = b"GET /cropped?t=1 HTTP/1.1\r\n\r\n"
        self.server.handle_request(client)
        response = b"".join(call.args[0] for call in client.sendall.call_args_list)
        headers, body = response.split(b"\r\n\r\n", 1)
        self.assertIn(b"Content-Length: 1600", headers)
        self.assertEqual(body, image)
        client.send.assert_not_called()
        with patch("builtins.open", mock_open()) as opened:
            self.assertTrue(self.server.save_cropped_image())
        opened().write.assert_called_once_with(image)

    def test_recognition_requires_crop_and_returns_rows(self):
        client = MagicMock()
        client.recv.return_value = b"GET /recognize HTTP/1.1\r\n\r\n"
        self.server.handle_request(client)
        self.assertIn(b"404 Not Found", client.sendall.call_args.args[0])

        self.server.cropped_data = b"jpeg"
        self.module.cube_colors.recognize_jpeg = MagicMock(
            return_value=[["W", "O", "R"], ["O", "Y", "Y"], ["B", "Y", "G"]]
        )
        client.reset_mock()
        self.server.handle_request(client)
        self.module.cube_colors.recognize_jpeg.assert_called_once_with(
            b"jpeg", saturation_boost=1.25)
        calls = client.sendall.call_args_list
        self.assertIn(b"200 OK", calls[0].args[0])
        self.assertEqual(json.loads(calls[1].args[0]), [
            ["W", "O", "R"], ["O", "Y", "Y"], ["B", "Y", "G"],
        ])

    def test_recognition_failure_and_stale_crop(self):
        self.server.cropped_data = b"old"
        self.server.image_data = None
        self.assertFalse(self.server.crop_image(0, 0, 10, 10))
        self.assertIsNone(self.server.cropped_data)

        self.server.cropped_data = b"jpeg"
        self.module.cube_colors.recognize_jpeg = MagicMock(
            side_effect=ValueError("Could not find a cube face")
        )
        client = MagicMock()
        client.recv.return_value = b"GET /recognize HTTP/1.1\r\n\r\n"
        self.server.handle_request(client)
        calls = client.sendall.call_args_list
        self.assertIn(b"500 Internal Server Error", calls[0].args[0])
        self.assertEqual(calls[1].args[0], b"Could not find a cube face")


if __name__ == "__main__":
    unittest.main()
