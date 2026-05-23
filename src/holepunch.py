"""NAT hole-punching + UDP reader for discord.py voice reception."""
import asyncio, struct, json, logging
logger = logging.getLogger(__name__)

async def holepunch_and_read(vc, receiver):
    """Enable voice reception: NAT hole-punch + UDP reader."""
    try:
        conn = vc._connection
        sock = vc.socket
        
        # 1. Speaking state registration
        if hasattr(vc, 'ws'):
            await vc.ws.send_as_json({'op':5,'d':{'speaking':1,'delay':0,'ssrc':vc.ssrc}})
            await asyncio.sleep(0.1)
            await vc.ws.send_as_json({'op':5,'d':{'speaking':0,'delay':0,'ssrc':0}})
            logger.info('Speaking state registered')
        
        # 2. NAT hole-punching via silence frames
        if sock and hasattr(vc, 'ssrc'):
            hdr = struct.pack('>BBHII', 0x80, 0x78, 1, 0, vc.ssrc)
            for _ in range(3):
                try: sock.send(hdr + b'\xf8\xff\xfe')
                except: pass
                await asyncio.sleep(0.05)
            logger.info('NAT hole-punched')
        
        # 3. Asyncio UDP reader if no DAVE
        if not getattr(conn, 'dave_session', None):
            sock.setblocking(False)
            loop = asyncio.get_running_loop()
            fd = sock.fileno()
            
            def on_read():
                if not receiver._running: return
                try:
                    data = sock.recv(2048)
                    if data and hasattr(conn, 'received_packet'):
                        conn.received_packet(data)
                except BlockingIOError: pass
                except Exception: pass
            
            loop.add_reader(fd, on_read)
            logger.info('UDP asyncio reader on fd=%d', fd)
        else:
            logger.info('DAVE active - native reader')
    except Exception as e:
        logger.error('holepunch error: %s', e)
