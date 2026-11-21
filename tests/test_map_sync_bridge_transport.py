"""Real TCP framing of fixed-map background channel + legacy aim path."""
from __future__ import annotations
import json
from pathlib import Path
import socket
import socketserver
import struct
import sys
import tempfile
import threading
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from bridge import BridgeHandler, BridgeServer
from map_library import MapLibrary, _compress


def exchange(sock, packet):
    data=json.dumps(packet, separators=(',', ':')).encode('utf-8')
    sock.sendall(struct.pack('>I', len(data))+data)
    head=sock.recv(4)
    if len(head)!=4:
        raise RuntimeError('no reply')
    n,=struct.unpack('>I',head)
    out=bytearray()
    while len(out)<n:
        next_chunk=sock.recv(n-len(out))
        if not next_chunk:
            raise RuntimeError('truncated reply')
        out+=next_chunk
    return json.loads(out)


class TestMapBridgeTransport(unittest.TestCase):
    def test_background_upload_and_aim_are_separate_sockets(self):
        with tempfile.TemporaryDirectory() as d:
            server=BridgeServer(('127.0.0.1', 0), BridgeHandler)
            server.map_library=MapLibrary(Path(d)/'maps')
            server.snapshot_dir=Path(d)
            server.print_snapshots=False
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            try:
                map_id='test_map_abcdef12'
                battle='test_battle_abcdef12'
                def req(action, **kw):
                    return {'type':'map_v1','action':action,
                            'map_id':map_id,'session_id':battle,**kw}
                addr=server.server_address
                with socket.create_connection(addr,timeout=3) as sync:
                    self.assertEqual(exchange(sync,req('hello',width=8,height=8,
                        water_y=7,witnesses=[],tiles=[]))['status'],'need_base')
                    self.assertEqual(exchange(sync,req('base_rows',y=0,rows=8,
                        data=_compress(b'\xff'*8+b'\x00'*8)))['status'],'received')
                    self.assertEqual(exchange(sync,req('base_done'))['status'],'ready')
                    self.assertEqual(exchange(sync,req('ping',revision=0)),
                                     {'status':'pong','revision':0})
                    with socket.create_connection(addr,timeout=3) as aim:
                        def aim_packet(revision):
                            return {'version':2,'id':7,'weapon':'unsupported',
                                    'water_y':7,'terrain':{'encoding':'map-library-ref-v1',
                                    'map_id':map_id,'session_id':battle,
                                    'revision':revision}}
                        reply=exchange(aim,aim_packet(0))
                        self.assertEqual(reply['status'],'unsupported')
                        files=list(Path(d).glob('snapshot-*.json'))
                        self.assertEqual(len(files),1)
                        stored=json.loads(files[0].read_text())
                        self.assertEqual(stored['map_cache']['full_map'],True)
                        self.assertEqual(stored['terrain']['encoding'],
                                         'zlib-base64-bitset-msb')
                        exchange(sync,req('patch',revision=1,
                            rect=[0,0,1,1],data=_compress(b'\x00\x00')))
                        stale=exchange(aim,aim_packet(0))
                        self.assertEqual(stale['status'],'incomplete')
                        self.assertIn('Cached map not synchronized',stale['message'])
            finally:
                server.shutdown()
                server.server_close()
                t.join(2)

if __name__ == '__main__':
    unittest.main()
