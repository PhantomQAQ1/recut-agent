from PIL import Image, ImageDraw, ImageFont, ImageFilter
import random, math
random.seed(7)
W,H=1920,1080
im=Image.new('RGB',(W,H)); p=im.load()
for y in range(H):
 for x in range(W):
  glow=max(0,1-math.hypot((x-1390)/1020,(y-420)/780))
  p[x,y]=(int(7+10*glow),int(13+19*glow),int(27+27*glow))
d=ImageDraw.Draw(im,'RGBA')
for x in range(0,W,80): d.line((x,0,x,H), fill=(110,166,184,13),width=1)
for y in range(0,H,80): d.line((0,y,W,y), fill=(110,166,184,13),width=1)
for i in range(55):
 x=random.randrange(850,1900); y=random.randrange(80,930); r=random.choice([1,1,2]); d.ellipse((x-r,y-r,x+r,y+r),fill=(164,218,218,90))
font='C:/Windows/Fonts/msyh.ttc'; bold='C:/Windows/Fonts/msyhbd.ttc'; eng='C:/Windows/Fonts/arial.ttf'; engb='C:/Windows/Fonts/arialbd.ttf'
def text(x,y,s,size,color=(240,247,245,255),f=font): d.text((x,y),s,font=ImageFont.truetype(f,size),fill=color)
def rr(box,rad,fill,outline=None,width=1): d.rounded_rectangle(box,rad,fill=fill,outline=outline,width=width)
# branding
rr((105,78,170,143),18,(84,229,210,255)); d.polygon([(125,95),(151,111),(125,128)],fill=(7,26,34,255))
text(190,82,'RECUT AGENT',34,f=engb)
text(107,235,'让创意，',86,f=bold)
text(107,350,'跨越语言成镜',86,(112,231,214,255),bold)
text(110,500,'AI 分镜与跨语言创作工作台',30,(214,228,230,255))
text(110,555,'从中文灵感到面向全球的创作素材',25,(156,180,190,255))
d.line((110,636,690,636),fill=(114,188,183,75),width=2)
text(110,667,'创意输入  /  智能分镜  /  双语检查  /  素材交付',22,(181,210,211,255))
rr((109,795,321,850),28,(23,73,75,220), (91,206,191,140),2)
text(138,806,'AI × 出海',23,(150,242,225,255),bold)
text(110,952,'STORIES BEYOND BORDERS',19,(112,153,166,255),engb)
# workflow art right panel
rr((1000,171,1802,858),32,(11,27,39,230),(114,204,199,100),2)
rr((1030,203,1772,269),16,(23,48,58,255))
for k,c in enumerate([(104,218,200,255),(236,178,99,230),(105,147,161,255)]): d.ellipse((1053+24*k,229,1065+24*k,241),fill=c)
text(1160,220,'STORYBOARD  /  CREATIVE WORKFLOW',16,(155,191,195,255),engb)
# three illustrative frames
def frame(x,y,idx,title):
 rr((x,y,x+213,y+221),16,(26,51,60,255),(104,170,172,100),2)
 # stylized cinematic mountains
 d.rectangle((x+2,y+2,x+211,y+145),fill=(30,65,75,255))
 d.ellipse((x+143,y+18,x+181,y+56),fill=(227,183,114,190))
 d.polygon([(x+2,y+125),(x+58,y+62),(x+108,y+124),(x+148,y+75),(x+211,y+130),(x+211,y+145),(x+2,y+145)],fill=(15,40,50,255))
 d.line((x+5,y+145,x+207,y+145),fill=(103,213,192,170),width=2)
 text(x+15,y+160,'0'+str(idx),18,(106,222,202,255),engb)
 text(x+52,y+159,title,18,(220,239,234,255),font)
for i,(x,title) in enumerate([(1048,'创意'),(1291,'分镜'),(1534,'表达')],1): frame(x,310,i,title)
for x in (1269,1512):
 d.line((x-4,418,x+9,418),fill=(117,225,207,255),width=3); d.polygon([(x+9,412),(x+17,418),(x+9,424)],fill=(117,225,207,255))
rr((1048,581,1750,685),15,(20,44,54,255))
text(1071,598,'中文创意',20,(116,223,205,255),bold); text(1071,636,'角色 · 镜头 · 画面',19,(176,201,203,255))
text(1354,613,'→',33,(120,220,202,255),eng)
text(1454,598,'双语素材',20,(228,193,135,255),bold); text(1454,636,'PROMPTS & ASSETS',17,(176,201,203,255),eng)
text(1050,753,'HUMAN CREATIVITY  +  AI ASSISTANCE',18,(119,167,171,255),engb)
im.save('poster/recut-cover-16x9.png',optimize=True)
print('Created 1920x1080 PNG')
