from PIL import Image, ImageDraw, ImageFont
import random
B='/home/claude/teg-tutorial/'
G=(0x17,0x3F,0x35); P=(0x21,0x58,0x4A); A=(0xE9,0xC4,0x6A); W=(255,255,255)
AN='/usr/share/fonts/truetype/google-fonts/ofl/anton/Anton-Regular.ttf'
MO='/usr/share/fonts/truetype/google-fonts/ofl/montserrat/Montserrat[wght].ttf'
def an(s): return ImageFont.truetype(AN,s)
def mo(s,w='Bold'):
    f=ImageFont.truetype(MO,s); f.set_variation_by_name(w); return f
def tw(d,t,f): return d.textlength(t,font=f)
def grain(im,amt=6):
    px=im.load(); random.seed(3)
    for y in range(0,im.height):
        for x in range(0,im.width,1):
            if random.random()<.5:
                r,g,b=px[x,y][:3]; n=random.randint(-amt,amt); px[x,y]=(max(0,min(255,r+n)),max(0,min(255,g+n)),max(0,min(255,b+n)))
    return im
def stage():
    im=Image.new('RGB',(1080,930),G); d=ImageDraw.Draw(im)
    # diagonal panel ala logo
    d.polygon([(800,0),(1080,0),(1080,930),(1010,930)],fill=P)
    d.line([(800,0),(1010,930)],fill=A,width=4)
    lg=Image.open(B+'assets/brand/logo-talented-putih.png').convert('RGBA')
    h=150; lg=lg.resize((int(lg.width*h/lg.height),h)); im.paste(lg,(56,56),lg)
    bd=Image.open(B+'assets/badges/pearson-pte-partner-2026.png').convert('RGBA')
    bw=200; bd=bd.resize((bw,int(bd.height*bw/bd.width)))
    plate=Image.new('RGB',(bw+24,bd.height+24),W); plate.paste(bd,(12,12),bd)
    im.paste(plate,(1080-56-plate.width,56))
    y=270
    k='PROMO TES PTE ACADEMIC'; f=mo(34,'ExtraBold')
    d.rectangle([56,y,56+tw(d,k,f)+28,y+56],fill=A); d.text((70,y+8),k,font=f,fill=G)
    y=330
    fh=an(300); d.text((48,y),'10%',font=fh,fill=A)
    x=48+tw(d,'10%',fh)+22
    d.text((x,y+70),'OFF',font=an(120),fill=W)
    d.text((x,y+215),'biaya booking tes',font=mo(30,'SemiBold'),fill=W)
    y=740
    d.text((56,y),'Berlaku s.d. 31 Desember 2026',font=mo(38,'ExtraBold'),fill=W)
    d.text((56,y+56),'8 test centre: Jakarta, Tangerang, Pontianak, Medan,',font=mo(27,'Medium'),fill=W)
    d.text((56,y+92),'Surabaya & Bali. Minta kode promo ke konsultan TEG.',font=mo(27,'Medium'),fill=W)
    return im
st=stage()
feed=Image.new('RGB',(1080,1350),G); feed.paste(st,(0,0))
ft=Image.open(B+'assets/brand/footer-hijau.png').convert('RGB'); feed.paste(ft,(0,930))
ImageDraw.Draw(feed).line([(0,930),(1080,930)],fill=A,width=3)
grain(feed,4).save('PTE Promo 10.png',optimize=True)
# story 1080x1920
s=Image.new('RGB',(1080,1920),G); d=ImageDraw.Draw(s)
s.paste(feed,(0,285))
f1=mo(34,'ExtraBold'); t='INFO TERBARU DARI TALENTED'
d.text(((1080-tw(d,t,f1))//2,120),t,font=f1,fill=A); d.rectangle([440,185,640,191],fill=A)
f2=mo(36,'ExtraBold'); t='Chat TEG untuk kode promonya'
d.text(((1080-tw(d,t,f2))//2,1700),t,font=f2,fill=W)
f3=mo(28,'Bold'); t='linktr.ee/talentededucationgroup'
d.text(((1080-tw(d,t,f3))//2,1770),t,font=f3,fill=A)
s.save('PTE Promo 10 Story.png',optimize=True)
