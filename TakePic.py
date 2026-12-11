# MicroPython Camera Web Server with Manual Crop Tool
# Serves captured images and allows manual cropping

import network
import socket
import time
import jpeg
import gc
import ujson
import cube_colors
from machine import Pin, PWM, SoftI2C
from camera import Camera, GrabMode, PixelFormat, FrameSize
from servo import Servos

CROP_SATURATION_NUMERATOR = 5
CROP_SATURATION_DENOMINATOR = 4
GRIPPER_COMMANDS = {
    ('left', 'open'): (4, 20),
    ('left', 'close'): (4, 0),
    ('left', 'rotate-left'): (0, 0),
    ('left', 'rotate-right'): (0, 90),
    ('right', 'open'): (12, 20),
    ('right', 'close'): (12, 0),
    ('right', 'rotate-left'): (8, 0),
    ('right', 'rotate-right'): (8, 90),
}

# AI Thinker-style ESP32-CAM pinout for generic firmware (data pins D0-D7).
cam = Camera(data_pins=[5, 18, 19, 21, 36, 39, 34, 35],
    vsync_pin=25,
    href_pin=23,
    sda_pin=26,
    scl_pin=27,
    pclk_pin=22,
    xclk_pin=0,
    xclk_freq=20000000,
    powerdown_pin=32,
    reset_pin=-1,
    pixel_format=PixelFormat.JPEG,
    frame_size=FrameSize.QVGA,
    jpeg_quality=90,
    fb_count=1,
    grab_mode=GrabMode.WHEN_EMPTY)

flash = PWM(Pin(4), freq=5000, duty_u16=0)
gripper_i2c = SoftI2C(Pin(15), Pin(14))
grippers = Servos(gripper_i2c)

class CameraWebServer:
    def __init__(self, ssid, password):
        self.ssid = ssid
        self.password = password
        self.image_data = None
        self.cropped_data = None
        self.server_socket = None
        
    def connect_wifi(self):
        """Connect to WiFi network"""
        wlan = network.WLAN(network.STA_IF)
        wlan.active(True)
        
        if not wlan.isconnected():
            print(f'Connecting to network {self.ssid}...')
            wlan.connect(self.ssid, self.password)
            
            while not wlan.isconnected():
                time.sleep(0.5)
                print('.', end='')
        
        print('\nNetwork connected!')
        print('IP address:', wlan.ifconfig()[0])
        return wlan.ifconfig()[0]
    
    def capture_image(self, quality=90, brightness=0, contrast=2, saturation=2,
                      use_flash=True, flash_level=2, exposure=None,
                      white_balance=2):
        """Capture image with specified settings"""
        if not (0 <= quality <= 100 and -2 <= brightness <= 2
                and -2 <= contrast <= 2 and -2 <= saturation <= 2
                and 0 <= flash_level <= 100
                and (exposure is None or exposure == 'auto'
                     or isinstance(exposure, int) and 0 <= exposure <= 1200)
                and 0 <= white_balance <= 4):
            raise ValueError("Camera settings are out of range")

        cam.quality = quality
        cam.brightness = brightness
        cam.contrast = contrast
        cam.saturation = saturation
        if exposure == 'auto':
            cam.exposure_ctrl = True
        elif exposure is not None:
            cam.exposure_ctrl = False
            cam.aec_value = exposure
        cam.whitebal = True
        cam.awb_gain = True
        cam.wb_mode = white_balance

        try:
            if use_flash and flash_level:
                flash.duty_u16(flash_level * 65535 // 100)
                time.sleep(0.1)

            # Discard a frame that may have been queued before the settings changed.
            self.image_data = None
            if cam.capture() is None:
                raise OSError("Failed to capture camera frame")
            self.image_data = cam.capture()
            if self.image_data is None:
                raise OSError("Failed to capture camera frame")
        finally:
            flash.duty_u16(0)
        
        # Save to file for processing
        with open('cube.jpg', 'wb') as f:
            f.write(self.image_data)
        self.cropped_data = None
        
        return True
    
    def crop_image(self, x1, y1, x2, y2):
        """Crop the current image"""
        self.cropped_data = None
        if not self.image_data:
            return False
        
        try:
            # Decode current image
            decoder = jpeg.Decoder(pixel_format="RGB888")
            dimensions = decoder.get_img_info(self.image_data)
            width = dimensions[0]
            height = dimensions[1]
            
            rgb_data = decoder.decode(self.image_data)
            
            # Validate crop coordinates
            x1 = max(0, min(x1, width))
            y1 = max(0, min(y1, height))
            x2 = max(x1, min(x2, width))
            y2 = max(y1, min(y2, height))
            
            # Calculate crop dimensions
            crop_width = x2 - x1
            crop_height = y2 - y1
            
            if crop_width <= 0 or crop_height <= 0:
                return False
            
            # Create cropped image data
            cropped_data = bytearray(crop_width * crop_height * 3)
            
            # Copy pixels while increasing HSV saturation without changing hue or value.
            for y in range(crop_height):
                for x in range(crop_width):
                    src_idx = ((y1 + y) * width + (x1 + x)) * 3
                    dst_idx = (y * crop_width + x) * 3
                    
                    if src_idx + 2 < len(rgb_data) and dst_idx + 2 < len(cropped_data):
                        red = rgb_data[src_idx]
                        green = rgb_data[src_idx + 1]
                        blue = rgb_data[src_idx + 2]
                        high = max(red, green, blue)
                        chroma = high - min(red, green, blue)
                        if chroma:
                            boosted = min(high, (chroma * CROP_SATURATION_NUMERATOR +
                                                 CROP_SATURATION_DENOMINATOR // 2) //
                                          CROP_SATURATION_DENOMINATOR)
                            cropped_data[dst_idx] = high - ((high - red) * boosted + chroma // 2) // chroma
                            cropped_data[dst_idx + 1] = high - ((high - green) * boosted + chroma // 2) // chroma
                            cropped_data[dst_idx + 2] = high - ((high - blue) * boosted + chroma // 2) // chroma
                        else:
                            cropped_data[dst_idx] = red
                            cropped_data[dst_idx + 1] = green
                            cropped_data[dst_idx + 2] = blue
            
            # Encode cropped image
            encoder = jpeg.Encoder(height=crop_height, width=crop_width, pixel_format="RGB888", quality=90)
            self.cropped_data = encoder.encode(cropped_data)
            
            return True
            
        except Exception as e:
            print(f"Crop error: {e}")
            return False
    
    def save_cropped_image(self):
        """Save the cropped image to file"""
        if self.cropped_data:
            with open('cube_cropped.jpg', 'wb') as f:
                f.write(self.cropped_data)
            return True
        return False
    
    def handle_request(self, client):
        """Handle HTTP request"""
        try:
            request = client.recv(1024).decode('utf-8')
            if not request:
                return
            
            # Parse request
            lines = request.split('\n')
            if len(lines) == 0:
                return
                
            request_line = lines[0]
            parts = request_line.split(' ')
            if len(parts) < 2:
                return
                
            method = parts[0]
            path = parts[1]
            
            # Route handling
            if path == '/':
                # Serve main HTML page
                with open('index.html', 'r') as f:
                    HTML_TEMPLATE = f.read()

                f.close()

                HTML_TEMPLATE = HTML_TEMPLATE.encode('utf-8')

                client.send('HTTP/1.1 200 OK\r\n')
                client.send('Content-Type: text/html\r\n')
                client.send(f'Content-Length: {len(HTML_TEMPLATE)}\r\n')
                client.send('Connection: close\r\n\r\n')
                client.send(HTML_TEMPLATE)
                
            elif path.startswith('/capture'):
                # Parse parameters
                params = {}
                if '?' in path:
                    query_string = path.split('?')[1]
                    for param in query_string.split('&'):
                        if '=' in param:
                            key, value = param.split('=')
                            params[key] = value
                
                # Capture with settings.
                try:
                    quality = int(params.get('quality', '90'))
                    brightness = int(params.get('brightness', '0'))
                    contrast = int(params.get('contrast', '2'))
                    saturation = int(params.get('saturation', '2'))
                    use_flash = params.get('flash', '1') == '1'
                    flash_level = int(params.get('flash_level', '2'))
                    exposure = params.get('exposure')
                    if exposure is not None and exposure != 'auto':
                        exposure = int(exposure)
                    white_balance = int(params.get('white_balance', '2'))
                    self.capture_image(quality, brightness, contrast, saturation,
                                       use_flash, flash_level, exposure,
                                       white_balance)
                except (ValueError, OSError, AttributeError) as e:
                    print(f"Capture error: {e}")
                    client.send('HTTP/1.1 500 Internal Server Error\r\n')
                    client.send('Content-Type: text/plain\r\n')
                    client.send('Connection: close\r\n\r\n')
                    client.send(str(e))
                    return
                
                client.send('HTTP/1.1 200 OK\r\n')
                client.send('Content-Type: text/plain\r\n')
                client.send('Connection: close\r\n\r\n')
                client.send('OK')

            elif path == '/recognize':
                if not self.cropped_data:
                    client.sendall(b'HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\nNo cropped image available')
                else:
                    try:
                        gc.collect()
                        result = cube_colors.recognize_jpeg(
                            self.cropped_data,
                            saturation_boost=CROP_SATURATION_NUMERATOR / CROP_SATURATION_DENOMINATOR)
                    except (ValueError, OSError, MemoryError) as e:
                        print(f"Recognition error: {e}")
                        client.sendall(b'HTTP/1.1 500 Internal Server Error\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n')
                        client.sendall(str(e).encode('utf-8'))
                    else:
                        body = ujson.dumps(result).encode('utf-8')
                        headers = ('HTTP/1.1 200 OK\r\n'
                                   'Content-Type: application/json\r\n'
                                   'Content-Length: {}\r\n'
                                   'Cache-Control: no-store\r\n'
                                   'Connection: close\r\n\r\n').format(len(body))
                        client.sendall(headers.encode('utf-8'))
                        client.sendall(body)

            elif path.split('?', 1)[0] == '/gripper':
                params = {}
                if '?' in path:
                    query_string = path.split('?', 1)[1]
                    for param in query_string.split('&'):
                        if '=' in param:
                            key, value = param.split('=', 1)
                            params[key] = value

                command = GRIPPER_COMMANDS.get(
                    (params.get('side'), params.get('action')))
                if command is None:
                    client.send('HTTP/1.1 400 Bad Request\r\n')
                    client.send('Content-Type: text/plain\r\n')
                    client.send('Connection: close\r\n\r\n')
                    client.send('Invalid gripper command')
                    return

                try:
                    grippers.position(*command)
                except (OSError, ValueError) as e:
                    print(f"Gripper error: {e}")
                    client.send('HTTP/1.1 500 Internal Server Error\r\n')
                    client.send('Content-Type: text/plain\r\n')
                    client.send('Connection: close\r\n\r\n')
                    client.send(str(e))
                    return

                client.send('HTTP/1.1 200 OK\r\n')
                client.send('Content-Type: text/plain\r\n')
                client.send('Connection: close\r\n\r\n')
                client.send('OK')

            elif path.startswith('/cropped'):
                # Serve cropped image
                if self.cropped_data and len(self.cropped_data) > 0:
                    print(f"Serving cropped image: {len(self.cropped_data)} bytes")
                    # Send headers first
                    response = b'HTTP/1.1 200 OK\r\n'
                    response += b'Content-Type: image/jpeg\r\n'
                    response += f'Content-Length: {len(self.cropped_data)}\r\n'.encode()
                    response += b'Cache-Control: no-cache, no-store, must-revalidate\r\n'
                    response += b'Pragma: no-cache\r\n'
                    response += b'Expires: 0\r\n'
                    response += b'Connection: close\r\n\r\n'
                    
                    # Send headers
                    client.sendall(response)
                    
                    # Send image data in chunks to avoid memory issues
                    chunk_size = 1024
                    for i in range(0, len(self.cropped_data), chunk_size):
                        chunk = self.cropped_data[i:i+chunk_size]
                        client.sendall(chunk)
                    
                    print("Cropped image sent successfully")
                else:
                    print("No cropped data available")
                    client.send(b'HTTP/1.1 404 Not Found\r\n')
                    client.send(b'Content-Type: text/plain\r\n')
                    client.send(b'Connection: close\r\n\r\n')
                    client.send(b'No cropped image available')

            elif path.startswith('/crop'):
                # Parse crop parameters
                params = {}
                if '?' in path:
                    query_string = path.split('?')[1]
                    for param in query_string.split('&'):
                        if '=' in param:
                            key, value = param.split('=')
                            params[key] = int(value)
                
                x1 = params.get('x1', 0)
                y1 = params.get('y1', 0)
                x2 = params.get('x2', 100)
                y2 = params.get('y2', 100)
                
                if self.crop_image(x1, y1, x2, y2):
                    client.send('HTTP/1.1 200 OK\r\n')
                else:
                    client.send('HTTP/1.1 500 Internal Server Error\r\n')
                    
                client.send('Content-Type: text/plain\r\n')
                client.send('Connection: close\r\n\r\n')
                client.send('OK')
                    
            elif path.startswith('/save_crop'):
                # Save cropped image to file
                if self.save_cropped_image():
                    client.send('HTTP/1.1 200 OK\r\n')
                else:
                    client.send('HTTP/1.1 500 Internal Server Error\r\n')
                    
                client.send('Content-Type: text/plain\r\n')
                client.send('Connection: close\r\n\r\n')
                client.send('OK')
                
            elif path.startswith('/image'):
                # Serve current image
                if self.image_data:
                    headers = (
                        'HTTP/1.1 200 OK\r\n'
                        'Content-Type: image/jpeg\r\n'
                        f'Content-Length: {len(self.image_data)}\r\n'
                        'Cache-Control: no-cache\r\n'
                        'Connection: close\r\n\r\n'
                    )
                    client.sendall(headers.encode())
                    client.sendall(self.image_data)
                else:
                    client.send('HTTP/1.1 404 Not Found\r\n')
                    client.send('Connection: close\r\n\r\n')
                    
            else:
                # 404 for other paths
                client.send('HTTP/1.1 404 Not Found\r\n')
                client.send('Connection: close\r\n\r\n')
                
        except Exception as e:
            print(f"Request error: {e}")
        finally:
            client.close()
    
    def start_server(self, port=80):
        """Start the web server."""
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.bind(('', port))
        self.server_socket.listen(5)
        
        print(f'Web server started on port {port}')
        print('Waiting for connections...')
        
        while True:
            try:
                client, addr = self.server_socket.accept()
                print(f'Client connected from {addr}')
                self.handle_request(client)
                gc.collect()
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"Server error: {e}")
        
        self.server_socket.close()
        print('Server stopped')

def main():
    # WiFi credentials
    SSID = 'DODO-31BF'
    PASSWORD = 'PU7QUYXQE7'
    
    # Create and start server
    server = CameraWebServer(SSID, PASSWORD)
    ip_address = server.connect_wifi()
    
    print(f"\nOpen your browser and go to: http://{ip_address}")
    print("Use the web interface to capture and crop images\n")
    
    server.start_server()

if __name__ == '__main__':
    main()
