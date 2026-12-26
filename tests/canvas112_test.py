"""1.12 offscreen Canvas gestures; no device, no services or profile data."""
import os,sys,math,random
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,os.environ.get('PYTHONPATH',str(Path.cwd())))
from PySide6.QtCore import Qt,QEvent,QPointF
from PySide6.QtGui import QMouseEvent,QColor,QImage
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import overlay as o

app=QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)
c=o.Canvas()
c.resize(512,492)
changes=[]
preview=[]
selections=[]
c.changed.connect(changes.append)
c.selectionChanged.connect(lambda:selections.append(c.selection))
c.backgroundPreview.connect(lambda x,y:preview.append((x,y)))
c.show()
app.processEvents()

def mouse(kind,xy,mod=Qt.NoModifier):
    r=c._rect()
    pos=r.topLeft()+QPointF(*xy)*(r.width()/480)
    event=QMouseEvent(kind,pos,c.mapToGlobal(pos),
                      Qt.NoButton if kind==move else Qt.LeftButton,
                      Qt.NoButton if kind==up else Qt.LeftButton,mod)
    QApplication.sendEvent(c,event)
    app.processEvents()
down,move,up=QEvent.MouseButtonPress,QEvent.MouseMove,QEvent.MouseButtonRelease

def drag(start,end,mod=Qt.NoModifier):
    mouse(down,start,mod)
    mouse(move,end,mod)
    mouse(up,end,mod)

def collide(layer):
    visible=[i for i in layer.items if i.enabled]
    return any(o._box(a).intersects(o._box(b)) for n,a in enumerate(visible) for b in visible[n+1:])

def reset(layer=None):
    c.set_background_mode(False)
    c.set_snapping(True)
    c.select(None)
    c.set_layer(layer or o.defaults())
    changes.clear()
    selections.clear()

def position(k):
    item=c.layer.get(k)
    return item.x,item.y

def safe(layer):
    for i in layer.items:assert o._inside(i.x,i.y,*o._extent(i.key,i.size))

def select_and_move():
    reset()
    drag((55,82),(420,135))
    assert c.selection==('cpu','gpu') and c.selected=='gpu' and not changes and len(selections)==1
    drag((320,109),(320,109),Qt.ControlModifier)
    assert c.selection==('cpu',)
    drag((320,109),(320,109),Qt.ControlModifier)
    assert c.selection==('cpu','gpu')
    drag((420,390),(250,350),Qt.ControlModifier)
    assert c.selection==('cpu','gpu','gpu_temp')
    drag((320,368),(320,368),Qt.ControlModifier)
    mouse(down,(160,109))
    mouse(move,(162,232))
    assert c._axes[0] and not changes and position('gpu')==(320,232)
    mouse(move,(162,237))
    assert c._axes==(True,True)
    mouse(up,(162,237))
    assert position('cpu')==(160,240) and position('gpu')==(320,240)
    assert len(changes)==1 and not any(c._axes)
    QTest.keyClick(c,Qt.Key_Right)
    QTest.keyClick(c,Qt.Key_Up,Qt.ShiftModifier)
    assert position('cpu')==(161,230) and position('gpu')==(321,230)
    assert len(changes)==3
    drag((161,230),(-350,-210))
    safe(c.layer)
    assert position('gpu')[0]-position('cpu')[0]==160 and position('gpu')[1]==position('cpu')[1]
    assert not collide(c.layer)
    old=c.layer
    mouse(down,position('gpu'))
    mouse(move,(313,212))
    QTest.keyClick(c,Qt.Key_Escape)
    mouse(up,(313,212))
    assert c.layer==old and len(changes)==4
    mouse(down,(45,212))
    mouse(move,(429,409))
    QTest.keyClick(c,Qt.Key_Escape)
    mouse(up,(429,409))
    assert c.selection==('cpu','gpu') and len(changes)==4
    drag(position('cpu'),position('cpu'))
    assert c.selection==('cpu',)
    drag((215,205),(215,205))
    assert not c.selection
    print('PASS marquee, Ctrl add/remove, rigid group, centre guides, nudge, circle and cancel')

def avoid_overlap():
    reset()
    drag((235,109),(275,109))
    assert c.layer.get('cpu').size==32 and not collide(c.layer)
    assert not collide(c.resize_selected(48))
    reset()
    drag((235,109),(275,109),Qt.AltModifier)
    assert c.layer.get('cpu').size==38 and collide(c.layer)
    drag(position('cpu'),(140,195))
    assert not collide(c.layer)
    reset()
    drag((160,109),(320,109))
    assert not collide(c.layer)
    reset()
    drag((160,109),(320,109),Qt.AltModifier)
    assert collide(c.layer) and position('cpu')==position('gpu')
    drag((320,109),(170,215))
    assert not collide(c.layer)
    reset()
    drag((160,109),(237,244))
    assert position('cpu')==(240,240)
    drag((240,240),(244,235),Qt.AltModifier)
    assert position('cpu')==(244,235)
    before=c.layer
    drag((244,235),(244,235))
    assert c.layer==before
    print('PASS resize and drag avoid overlap, Alt bypass, existing overlaps separable, no-op click')

def arrange():
    base=o.defaults()
    for key in o.KEYS:base=base.update(key,enabled=False)
    keys=('cpu','gpu','ram')
    for vertical in (False,True):
        start=base
        for key,x,y,size in zip(keys,(121,224,363),(131,213,331),(18,20,21)):
            if vertical:x=240+(x-240)//3
            else:y=240+(y-240)//3
            start=start.update(key,enabled=True,x=x,y=y,size=size)
        modes=('left','hcenter','right','space_y') if vertical else ('top','vcenter','bottom','space_x')
        for mode in modes:
            reset(start)
            c.select_many(keys)
            assert c.align(mode) and len(changes)==1 and not collide(c.layer),mode
            boxes=[o._box(c.layer.get(k)) for k in keys]
            if mode=='space_y':
                a,b,d=boxes
                assert abs((b.top()-a.bottom())-(d.top()-b.bottom()))<=1.01
            elif mode=='space_x':
                a,b,d=boxes
                assert abs((b.left()-a.right())-(d.left()-b.right()))<=1.01
            else:
                values=[{'hcenter':r.center().x(),'vcenter':r.center().y(),'left':r.left(),
                         'right':r.right(),'top':r.top(),'bottom':r.bottom()}[mode] for r in boxes]
                assert max(values)-min(values)<=1.01
            safe(c.layer)
    reset()
    c.select_many(('cpu','gpu'))
    assert not c.align('hcenter') and not changes
    assert not c.align('space_x')
    assert c.layer==o.defaults()
    print('PASS all eight alignment commands and atomic refusal on impossible layouts')

def background():
    reset(o.defaults().pan(0,0,scale=50))
    c.select('cpu')
    c.set_background_mode(True)
    bg=QImage(480,480,QImage.Format_RGB32)
    bg.fill(QColor('#c15941'))
    c.set_background(bg)
    mouse(down,(160,109))
    mouse(move,(213,181))
    assert preview and preview[-1]==(52,72) and not changes
    QTest.keyClick(c,Qt.Key_Escape)
    mouse(up,(213,181))
    assert preview[-1]==(0,0) and not changes
    drag((160,109),(215,145))
    assert preview[-1]==(56,36) and len(changes)==1 and position('cpu')==(160,109)
    QTest.keyClick(c,Qt.Key_Left)
    assert preview[-1]==(54,36) and len(changes)==2
    img=c.grab().toImage()
    def color(x,y):
        p=(c._rect().topLeft()+QPointF(x,y))*img.devicePixelRatio()
        return img.pixelColor(p.toPoint()).name()
    assert color(140,235)=='#000000' and color(350,235)=='#c15941'
    drag((260,250),(560,-10))
    assert preview[-1]==(120,-120)
    assert c.selection==('cpu',)
    mouse(down,(260,250))
    mouse(move,(160,180))
    c.hide()
    c.show()
    app.processEvents()
    mouse(up,(160,180))
    assert preview[-1]==(120,-120) and len(changes)==3
    c.set_background_mode(False)
    assert c.selection==('cpu',) and not c.background_mode
    print('PASS background drag, preview, actual pixels, arrow, clamping, Esc and hide')

def editor_roundtrip():
    from meter_ui import MeterDialog
    from types import SimpleNamespace
    initial=o.defaults().pan(0,0,scale=70)
    dlg=MeterDialog(None,mode=2,media_title='Backdrop.png',layer=initial)
    dlg.resize(740,468)
    dlg.open()
    gpu=SimpleNamespace(name='Test GPU',util=25,used=40,total=1024,temperature=52,power=50)
    sample=SimpleNamespace(stamp=1799904345000,cpu=53,cpu_temp=46,cpu_source='Test',
                           total=32768,available=8192,gpus=(gpu,))
    dlg.present(sample,'')
    bg=QImage(480,480,QImage.Format_RGB32)
    bg.fill(QColor('#112332'))
    dlg.set_background(bg)
    app.processEvents()
    editor=dlg.editor
    view=dlg.canvas
    def pixel(x,y):
        r=view._rect()
        return (r.topLeft()+QPointF(x,y)*(r.width()/480)).toPoint()
    def gesture(a,b):
        QTest.mousePress(view,Qt.LeftButton,Qt.NoModifier,pixel(*a))
        QTest.mouseMove(view,pixel(*b))
        dlg.present(sample,'')
        QTest.mouseRelease(view,Qt.LeftButton,Qt.NoModifier,pixel(*b))
        app.processEvents()
    try:
        gesture((55,81),(410,133))
        selected=('cpu','gpu')
        assert view.selection==selected and not editor.undo.isEnabled()
        assert editor.alignment['top'].isEnabled() and not editor.alignment['space_x'].isEnabled()
        gesture((160,109),(160,198))
        group=view.layer
        assert len(editor._undo)==1 and group!=initial and group.get('cpu').y==group.get('gpu').y
        editor.undo.click()
        assert view.selection==selected and view.layer==initial
        editor.redo.click()
        assert view.layer==group and view.selection==selected
        view.select('gpu')
        QTest.keyClick(view,Qt.Key_Down,Qt.ShiftModifier)
        view.select_many(selected)
        editor.alignment['top'].trigger()
        assert view.layer==group
        editor.undo.click()
        assert view.layer.get('gpu').y==group.get('gpu').y+10
        editor.redo.click()
        editor.move_bg.click()
        assert view.background_mode and not editor.arrange.isEnabled()
        gesture((160,198),(190,220))
        positioned=view.layer
        assert positioned.items==group.items and positioned.bx and positioned.by
        assert editor.center_bg.isEnabled()
        editor.undo.click()
        assert view.layer==group and not editor.center_bg.isEnabled()
        editor.redo.click()
        assert view.layer==positioned
        editor.center_bg.click()
        assert view.layer==group
        editor.move_bg.click()
        assert not view.background_mode
        print('PASS minimum editor, grouped undo/redo, menu action, background offsets and centre')
    finally:dlg.reject()

def random_groups():
    rng=random.Random(7)
    base=o.defaults()
    for _ in range(1000):
        keys=tuple(rng.sample(('cpu','gpu','cpu_temp','gpu_temp','time'),rng.randint(1,4)))
        shifted=o._bounded_shift(base,keys,rng.randint(-450,450),rng.randint(-450,450),True)
        safe(shifted)
        assert not collide(shifted)
        assert len({(shifted.get(k).x-base.get(k).x,shifted.get(k).y-base.get(k).y) for k in keys})==1
    print('PASS 1000 collision-free rigid translations')

try:
    select_and_move()
    avoid_overlap()
    arrange()
    background()
    random_groups()
    editor_roundtrip()
    print('PASS canvas112',app.devicePixelRatio())
finally:c.close()
