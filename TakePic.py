# MicroPython Camera Web Server with Manual Crop Tool
# Serves captured images and allows manual cropping

import network
import socket
import time
import jpeg
import gc
from machine import Pin
from camera import Camera, GrabMode, PixelFormat, FrameSize, GainCeiling

cam = Camera(pixel_format=PixelFormat.JPEG,
    frame_size=FrameSize.QVGA,
    jpeg_quality=90,
    fb_count=1,
    grab_mode=GrabMode.WHEN_EMPTY)

flash = Pin(4, Pin.OUT)  # GPIO pin for flash control

# Initialize camera
def init_camera():
    """Initialize the camera with default settings"""
    cam.init()
    return True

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
    
    def capture_image(self, quality=10, brightness=0, contrast=0, saturation=0, use_flash=True):
        """Capture image with specified settings"""
        # Note: The camera settings are not implemented for this camera module
        # You would need to add the appropriate camera control methods here
        
        if use_flash:
            flash.value(1)
            time.sleep(0.1)  # Give flash time to turn on

        # Capture image
        self.image_data = cam.capture()

        # Flash off
        flash.value(0)
        
        # Save to file for processing
        with open('cube.jpg', 'wb') as f:
            f.write(self.image_data)
        
        return True
    
    def crop_image(self, x1, y1, x2, y2):
        """Crop the current image"""
        if not self.image_data:
            return False
        
        try:
            # Decode current image
            decoder = jpeg.Decoder(format="RGB888")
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
            
            # Copy pixel data
            for y in range(crop_height):
                for x in range(crop_width):
                    src_idx = ((y1 + y) * width + (x1 + x)) * 3
                    dst_idx = (y * crop_width + x) * 3
                    
                    if src_idx + 2 < len(rgb_data) and dst_idx + 2 < len(cropped_data):
                        cropped_data[dst_idx] = rgb_data[src_idx]
                        cropped_data[dst_idx + 1] = rgb_data[src_idx + 1]
                        cropped_data[dst_idx + 2] = rgb_data[src_idx + 2]
            
            # Encode cropped image
            encoder = jpeg.Encoder(height=crop_height, width=crop_width, format="RGB888", quality=90)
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
                
                # Capture with settings
                quality = int(params.get('quality', '10'))
                brightness = int(params.get('brightness', '0'))
                contrast = int(params.get('contrast', '0'))
                saturation = int(params.get('saturation', '0'))
                use_flash = params.get('flash', '0') == '1'
                
                self.capture_image(quality, brightness, contrast, saturation, use_flash)
                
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
                    client.send(response)
                    
                    # Send image data in chunks to avoid memory issues
                    chunk_size = 1024
                    for i in range(0, len(self.cropped_data), chunk_size):
                        chunk = self.cropped_data[i:i+chunk_size]
                        client.send(chunk)
                    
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
                    client.send('HTTP/1.1 200 OK\r\n')
                    client.send('Content-Type: image/jpeg\r\n')
                    client.send(f'Content-Length: {len(self.image_data)}\r\n')
                    client.send('Cache-Control: no-cache\r\n')
                    client.send('Connection: close\r\n\r\n')
                    client.send(self.image_data)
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
        """Start the web server"""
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
    # Initialize camera
    init_camera()
        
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
