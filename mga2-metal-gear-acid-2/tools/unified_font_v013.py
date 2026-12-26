"""Native Unifont16 in existing18px GCX cells; no renderer/code changes."""
from functools import lru_cache
import os
from pathlib import Path
from PIL import Image
from font_probe import pack_glyph
ROOT=Path(__file__).resolve().parents[1]
FONT=Path(os.environ.get('MGA2_FONT_UNIFONT', ROOT/'reference/fonts/unifont-18.0.01/unifont-18.0.01.hex'))
PUNCT='，。！？、；：‘’“”「」『』《》〈〉【】（）…‥'
def selected(c):
 return len(c)==1 and ('\u3400'<=c<='\u9fff' or c in PUNCT)
@lru_cache(maxsize=1)
def read_hex():
 result={}
 for line in FONT.read_text(encoding='ascii').splitlines():
  cp,bitmap=line.split(':');raw=bytes.fromhex(bitmap)
  if len(raw) not in (16,32):raise ValueError(f'Unsupported native bitmap: {cp}')
  assert int(cp,16) not in result
  result[int(cp,16)]=raw
 return result
@lru_cache(maxsize=4096)
def native_image(c):
 raw=read_hex().get(ord(c))
 if raw is None:raise ValueError(f'Missing Unifont glyph {c!r} U+{ord(c):04X}')
 width=len(raw)//2;out=Image.new('L',(width,16));stride=width//8
 for y in range(16):
  bits=int.from_bytes(raw[y*stride:(y+1)*stride],'big')
  for x in range(width):out.putpixel((x,y),255 if bits&(1<<(width-x-1)) else 0)
 if not out.getbbox() and c not in ' \u3000':raise ValueError(f'Empty Unifont glyph {c!r}')
 return out
@lru_cache(maxsize=4096)
def unified_glyph(c):
 image=native_image(c);cell=Image.new('L',(18,18));cell.paste(image,((18-image.width)//2,1))
 return pack_glyph(cell)

def game_half(packed):
 """Offline emulation of BOOT9BF04: occupied 2x2 samples -> LUT intensity.

 This is a font comparison only. Palette/shadow/background are not game proof.
 """
 from font_probe import glyph_image
 source=glyph_image(packed,18);out=Image.new('L',(9,9))
 # PRX HI16/LO16 relocations at9BFEC/9BFFC are0x10005/0x10006:
 # the pointer0x9300 is relative to PT_LOAD segment1(0x1D7440).
 boot=(ROOT/'original/extracted/PSP_GAME/SYSDIR/BOOT.BIN').read_bytes()
 lut=boot[0x1d7440+0x9380:0x1d7440+0x9385]
 assert len(lut)==5 and max(lut)<=3
 for y in range(9):
  for x in range(9):
   count=sum(source.getpixel((2*x+dx,2*y+dy))>0 for dy in range(2) for dx in range(2))
   out.putpixel((x,y),lut[count]*85)
 return out
