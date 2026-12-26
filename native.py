"""QiaoSiBo player 98.0 custom theme records and a separate display-only values channel."""
from dataclasses import dataclass
import math
import re
import struct
import time

import panel

# Field number in a theme, byte offset in a measurement and scale on the wire.
# The time field is drawn by an Android TextClock and has no sensor payload.
FIELDS={'cpu_temp':(2,4,10),'cpu':(5,11,10),'ram':(6,13,1),'gpu_temp':(13,29,1),
        'gpu':(14,31,1),'time':(19,None,1),'vram':(23,41,1),'power':(26,47,1)}


@dataclass
class Launch:
    """One pending display. Publish stamp + packet together during encode and USB copy."""
    latest:tuple[int,bytes] | None
    accepted:int=0

    def reading(self):
        current=self.latest
        if not current or not 0<=time.time_ns()//1_000_000-current[0]<=4000:
            raise ValueError('感測資料不足或已過期，未切換畫面。請確認來源後再投放。')
        return current


@dataclass(frozen=True)
class Live:
    data:bytes
    layout:bytes
    values:bytes
    launch:Launch | None=None


def _theme(body):
    # Custom theme frames count their trailing checksum. Regular 0x15 and
    # 0x1F messages use the player's older length convention.
    head=b'\xaa\xf5'+struct.pack('<HBB',len(body)+3,3,0x39)+body
    return head+bytes([sum(head)&255])


def background(name):
    if not panel.METER_NAME.fullmatch(name):raise ValueError('監看背景檔名無效。')
    return _theme(bytes((1,1,3))+name.encode('ascii').ljust(32,b'\0')+bytes(4))


def layout(positions):
    if not 1<=len(positions)<=8:raise ValueError('請選擇 1 到 8 項數值。')
    body=bytearray((len(positions),0))
    for key,(x,y,size,color) in positions.items():
        if (key not in FIELDS or not 0<=x<480 or not 0<=y<480 or not 8<=size<=60
                or not re.fullmatch('[0-9a-fA-F]{6}',color)):
            raise ValueError('數值位置或顏色超出面板範圍。')
        # Labels and units live on the immutable background, only the number changes.
        body.extend(struct.pack('<BB3sHHH6s',1,FIELDS[key][0],b'',x,y,size,color.encode()))
    return _theme(body)


def values(sample,index,keys):
    card=sample.gpus[index] if 0<=index<len(sample.gpus) else None
    available=sample.available
    ram=100*(1-available/sample.total) if sample.total and available is not None else None
    vram=100*card.used/card.total if card and card.total and card.used is not None else None
    readings=dict(cpu=sample.cpu,ram=ram,cpu_temp=sample.cpu_temp,vram=vram,
                  gpu=card.util if card else None,gpu_temp=card.temperature if card else None,
                  power=card.power if card else None)
    body=bytearray(150)
    for key in keys:
        _,offset,multiplier=FIELDS[key]
        if offset is None:continue
        number=readings[key]
        if number is None or not math.isfinite(number) or not 0<=number*multiplier<=65535:
            raise ValueError('缺少選取的感測值，請稍候或取消勾選該項。')
        struct.pack_into('<H',body,offset,int(number*multiplier+.5))
    return panel.packet(0x15,bytes(body))


def update(device,live):
    if device.send(live.values)!=b'2':
        raise RuntimeError('面板未確認更新數值。')


def activate(device,name,live):
    for frame in (background(name),live.layout):
        if device.send(frame)!=b'0':
            raise RuntimeError('面板未接受自訂排版。')
        time.sleep(.12)
    update(device,live)
