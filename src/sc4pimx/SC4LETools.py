"""SC4 Lot Editor (LE) tools for editing building lots."""
import datetime
import io
import logging
import os
import random
import time

import wx
import wx.lib.agw.balloontip as BT
from PIL import Image, ImageDraw

from .SC4Constants import S3D_TYPE as _S3D_TID

logger = logging.getLogger(__name__)

# Sentinel for "not yet resolved" caches (distinct from a resolved None).
_UNSET = object()
MULTI_FSH_LABEL = "Multi"
TEXTURE_STRIP_TILE_SIZE = 96
TEXTURE_WEALTH_LABELS = {0x0000: "0", 0x1000: "$", 0x2000: "$$", 0x3000: "$$$"}

# Corner-dot badge colours for prop/flora behaviours; matches P&P's palette.
BEHAVIOR_DOT_COLOURS = {
    "day_night": (0x63, 0x66, 0xF1),   # indigo
    "timed": (0xF5, 0x9E, 0x0B),       # amber
    "seasonal": (0x10, 0xB9, 0x81),    # emerald
    "chance": (0xF4, 0x3F, 0x5E),      # rose
}

# Thumbnail decoding happens on the GUI thread because it creates wx.Bitmap
# objects. Process as much as fits in a short slice, then let wx service input
# and painting before continuing.
_THUMBNAIL_TIMESLICE_SECONDS = 0.010

try:
    import win32gui
except ImportError:
    win32gui = None

from . import FSHConverter, treeDnD
from .ATCReader import *
from .config import load_lot_editor
from .paths import asset_path, ensure_user_data_dir, image_db_path, user_data_path
from .SC4Data import *
from .SC4OpenGL import *
from .TablerIcons import icon_bundle, icon_button, icon_toggle_button, set_button_icon
from .UITheme import asset_card_colours, is_dark, select
from .translation import *
from .util import basic_cmp


def _month_names():
    return (LEXMonthJan, LEXMonthFeb, LEXMonthMar, LEXMonthApr, LEXMonthMay, LEXMonthJun,
            LEXMonthJul, LEXMonthAug, LEXMonthSep, LEXMonthOct, LEXMonthNov, LEXMonthDec)


def _fmt_hour(value):
    v = float(value)
    h = int(v) % 24
    m = int(round((v - int(v)) * 60)) % 60
    return '%02d:%02d' % (h, m)


def _fmt_date(month, day):
    m = int(month)
    if 1 <= m <= 12:
        return '%s %d' % (_month_names()[m - 1], int(day))
    return '%02d-%02d' % (m, int(day))


def CmpTGI(tgi1, tgi2):
    if tgi1[0] == tgi2[0]:
        if tgi1[1] == tgi2[1]:
            return basic_cmp(tgi1[2], tgi2[2])
        else:
            return basic_cmp(tgi1[1], tgi2[1])
    else:
        return basic_cmp(tgi1[0], tgi2[0])


class TreeDropTarget(wx.PyDropTarget):

    def __init__(self, tree):
        wx.PyDropTarget.__init__(self)
        self._makeObjects()
        self.tree = tree

    def _makeObjects(self):
        self.data = treeDnD.DropData()
        comp = wx.DataObjectComposite()
        comp.Add(self.data)
        self.comp = comp
        self.SetDataObject(comp)

    def OnEnter(self, x, y, d):
        return d

    def OnLeave(self):
        pass

    def OnDrop(self, x, y):
        self.item, self.flags = self.tree.HitTest((x, y))
        return True

    def OnDragOver(self, x, y, d):
        item, flags = self.tree.HitTest((x, y))
        if item:
            self.tree.EnsureVisible(item)
            pyData = self.tree.GetPyData(item)
            if pyData:
                if pyData.__class__ != GroupProxy:
                    return wx.DragNone
                return d
            return wx.DragNone
        return wx.DragNone

    def OnData(self, x, y, d):
        item, flags = self.tree.HitTest((x, y))
        if item:
            if self.GetData():
                data = self.data.getObject()
                pyData = self.tree.GetPyData(item)
                bOk = False
                if pyData.kind == 0 and data.__class__ == BaseProxy:
                    bOk = True
                else:
                    if pyData.kind == 1 and data.__class__ == OverlayProxy:
                        bOk = True
                    elif pyData.kind == 4 and data.__class__ == PropProxy:
                        bOk = True
                    elif pyData.kind == 2 and data.__class__ == PropProxy:
                        bOk = True
                    elif pyData.kind == 2 and data.__class__ == FamilyProxy:
                        bOk = True
                    if bOk:
                        pyData.AddItem(data.what, self.tree)
                        return d
                return wx.DragNone
            return d


def CreateIID():
    init = datetime.datetime(2005, 5, 5, 21, 24, 15)
    today = datetime.datetime.today()
    dt = today - init
    dt = dt.days * 24 * 3600 + dt.seconds
    first = random.randrange(0, 15)
    IID = first * 268435456 + (dt & 268435455)
    return IID


class GroupProxy():

    def __init__(self, name, kind):
        self.name = name
        self.IID = CreateIID()
        self.kind = kind
        self.items = []
        self.itemIdx = None
        return

    def Save(self, fout):
        fout.write('group = GroupProxy( "%s" , %d )\n' % (self.name, self.kind))
        for item in self.items:
            if isinstance(item, tuple):
                fout.write('group.AddItem( (%s) )\n' % ','.join([ hex2str(i) for i in item ]))
            elif self.kind == 0 or self.kind == 1:
                fout.write('group.AddItem( %s )\n' % hex2str(item - 3))
            else:
                fout.write('group.AddItem( %s )\n' % hex2str(item))

        fout.write('self.AddGroup( group )\n\n')

    def AddToTree(self, tree):
        root = None
        if self.kind == 0:
            root = tree.personalBaseTexturesItem
        else:
            if self.kind == 1:
                root = tree.personalOverlayTexturesItem
            elif self.kind == 2:
                root = tree.personalPropsItem
            elif self.kind == 4:
                root = tree.personalFloraItem
            if root:
                self.itemIdx = tree.AppendItem(root, self.name)
                tree.SetPyData(self.itemIdx, self)
                if self.kind == 2:
                    for item in self.items:
                        if not isinstance(item, tuple):
                            try:
                                sub = VirtualDat.this.categories[item]
                            except KeyError:
                                continue

                            idx = tree.AppendItem(self.itemIdx, sub.Name)
                            tree.SetPyData(idx, sub.ID)

        return

    def RemoveItem(self, what):
        try:
            value = what.what
        except Exception:
            value = what

        if self.kind == 0 or self.kind == 1:
            value = what.what + 3
        if value in self.items:
            self.items.remove(value)

    def AddItem(self, what, tree=None):
        if self.kind == 0 or self.kind == 1:
            if what + 3 not in self.items:
                self.items.append(what + 3)
        if self.kind == 2 or self.kind == 3:
            if isinstance(what, tuple):
                if what not in self.items:
                    self.items.append(what)
            elif what not in self.items:
                self.items.append(what)
                if self.itemIdx is not None and tree is not None:
                    try:
                        sub = VirtualDat.this.categories[what]
                    except KeyError:
                        return

                    idx = tree.AppendItem(self.itemIdx, sub.Name)
                    tree.SetPyData(idx, sub.ID)
                    tree.Refresh(False)
        if self.kind == 4:
            if isinstance(what, tuple):
                if what not in self.items:
                    self.items.append(what)
        return

    def Display(self, lstCtrl):
        if self.kind == 0 or self.kind == 1:
            lst = [ VirtualDat.this.getEntry(2058686020, 159781726, IID) for IID in self.items ]
            lst = [ desc for desc in lst if desc is not None ]
            lst.sort(key=lambda n: n.tgi)
            if self.kind == 0:
                il = VirtualDat.this.ilBase
            else:
                il = VirtualDat.this.ilOver
            lstCtrl.Reset(il, lst, FillListForTex, DisplayNameForTex)
        else:

            def GetDescFromTGI(tgi):
                selectedDesc = None
                if isinstance(tgi, tuple):
                    t = tgi[0]
                    g = tgi[1]
                    i = tgi[2]
                    possibles = filter(lambda desc: desc.exemplar.entry.tgi[0] == t and desc.exemplar.entry.tgi[1] == g and desc.exemplar.entry.tgi[2] == i, VirtualDat.this.categories[210746660].descriptors)
                    for desc in possibles:
                        selectedDesc = desc
                        break

                return selectedDesc

            lst = [ GetDescFromTGI(tgi) for tgi in self.items ]
            lst = [ desc for desc in lst if desc is not None ]
            lst.sort(key=lambda n: n.name.upper())
            lstCtrl.Reset(VirtualDat.this.ilStandardModels, lst, FillListForProps, DisplayNameForPropsName)
        return


def BuildImageForTGI(tgi, size=128):
    fileName = str(image_db_path('%s-%s.jpg' % (hex2str(tgi[1]), hex2str(tgi[2])), large=True))
    if not os.path.exists(fileName):
        fileName = str(asset_path('other', 'NoPreview.jpg'))
    return Image.open(fileName).convert('RGB').resize((size, size), Image.BICUBIC)


def BitmapFromPIL(pilz):
    image = wx.Image(pilz.size[0], pilz.size[1])
    image.SetData(pilz.convert('RGB').tobytes())
    return image.ConvertToBitmap()


_ATC_TID = 698733036   # 0x29a5d1ec
EFFECT_CATEGORY_ID = 0x0c8fbc00
VISUAL_EFFECT_NAME_PROP = 0xc98204b8


def _is_model_tid(tid):
    """Whether the RKT-pointed entry has a renderable thumbnail in the ImageDB."""
    return tid == _S3D_TID or tid == _ATC_TID


def BuildImagesForPropStates(exemplar, size=128):
    rkt0 = exemplar.GetProp(662775840)
    rkt1 = exemplar.GetProp(662775841)
    rkt3 = exemplar.GetProp(662775843)
    rkt4 = exemplar.GetProp(662775844)
    rkt5 = exemplar.GetProp(662775845)
    if rkt0 and _is_model_tid(rkt0[0]):
        return [BuildImageForTGI(tuple(rkt0), size)]
    elif rkt1 and _is_model_tid(rkt1[0]):
        return [BuildImageForTGI(tuple(rkt1), size)]
    elif rkt3 and _is_model_tid(rkt3[0]):
        return [BuildImageForTGI(tuple(rkt3[0:2] + [rkt3[-1]]), size)]
    elif rkt4:
        nbChoices = len(rkt4) // 8
        images = []
        for cb in range(nbChoices):
            rkt = rkt4[cb * 8:cb * 8 + 8]
            rkt = rkt[4:]
            tgi = (0, 0, 0)
            if rkt[0] == 662775840 and _is_model_tid(rkt[1]):
                tgi = tuple(rkt[1:])
            elif rkt[0] == 662775841 and _is_model_tid(rkt[1]):
                tgi = tuple(rkt[1:])
            elif rkt[0] == 662775845 and _is_model_tid(rkt[1]):
                tgi = tuple(rkt[1:])
            images.append(BuildImageForTGI(tgi, size))
        return images
    elif rkt5 and _is_model_tid(rkt5[0]):
        return [BuildImageForTGI(tuple(rkt5), size)]
    return [Image.open(asset_path('other', 'NoPreview.jpg')).convert('RGB').resize((size, size), Image.BICUBIC)]


def prop_preview_gif_path(exemplar):
    """Path to a prop's looping preview GIF if one was generated, else None.

    Resolves the prop's model resource keys the same way the static thumbnail
    does (BuildImagesForPropStates) and checks for a sibling ``.gif`` in the
    image DB. Only animated (ATC) props ever get a GIF generated, so the file's
    mere existence is the gate -- no need to re-derive the resource type here.
    """
    candidates = []
    for pid in (662775840, 662775841, 662775845):
        rkt = exemplar.GetProp(pid)
        if rkt and len(rkt) >= 3:
            candidates.append((rkt[1], rkt[2]))
    rkt3 = exemplar.GetProp(662775843)
    if rkt3 and len(rkt3) >= 3:
        candidates.append((rkt3[1], rkt3[-1]))
    # ResourceKeyType4 packs one or more 8-value state records; the last 4 of
    # each are (propID, type, group, instance). Animated props commonly use this
    # (timed / day-night), so resolve it the same way BuildImagesForPropStates
    # does, else their GIF is never found.
    rkt4 = exemplar.GetProp(662775844)
    if rkt4:
        for cb in range(len(rkt4) // 8):
            record = rkt4[cb * 8:cb * 8 + 8][4:]
            if len(record) >= 4 and record[0] in (662775840, 662775841, 662775845):
                candidates.append((record[2], record[3]))
    for group, instance in candidates:
        path = str(image_db_path('%s-%s.gif' % (hex2str(group), hex2str(instance)), large=True))
        if os.path.exists(path):
            return path
    return None


def BuildImageForProp(exemplar):
    images = BuildImagesForPropStates(exemplar, 128)
    if len(images) == 1:
        return (BitmapFromPIL(images[0]), False)
    fullImage = Image.new('RGB', (128 * len(images), 128))
    draw = ImageDraw.Draw(fullImage)
    for idx, img in enumerate(images):
        fullImage.paste(img.convert('RGB'), (128 * idx, 0))
        draw.rectangle((128 * idx, 0, 128 * idx + 127, 127), outline=(255, 255, 255))
    return (BitmapFromPIL(fullImage), True)


class ImageListCtrl(wx.ListCtrl):

    def __init__(self, frame, parent, il, entries, fnFill, fnPrint):
        wx.ListCtrl.__init__(self, parent, -1, style=wx.LC_SINGLE_SEL | wx.LC_ICON | wx.LC_AUTOARRANGE | wx.LC_HRULES | wx.LC_VRULES)
        self.Reset(il, entries, fnFill, fnPrint)
        self.Bind(wx.EVT_LIST_BEGIN_DRAG, self.OnBeginDrag)
        self.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnItemListSelected)
        self.Bind(wx.EVT_MENU, self.OnRemoveItem, id=wx.ID_CUT)
        self.SetAcceleratorTable(wx.AcceleratorTable([(wx.ACCEL_NORMAL, wx.WXK_DELETE, wx.ID_CUT)]))
        self.parent = frame
        tipballoon = BT.BalloonTip(message='PIM')
        tipballoon.SetTarget(self)
        tipballoon.SetStartDelay(500)
        if win32gui is not None:
            win32gui.SendMessage(self.GetHandle(), 4096 + 53, 0, 64 + 10)

    def OnRemoveItem(self, event):
        group = self.parent.IsItPersonalGroup(self.parent.currentItem)
        if group is not None:
            items = self.GetSelectedItems()
            for idx in items:
                data = self.GetPyData(idx)
                group.RemoveItem(data)
                self.DeleteItem(idx)
                break

        return

    def OnBalloonPopup(self, tipballoon, mousePos):
        mousePosX, mousePosY = self.ScreenToClientXY(mousePos[0], mousePos[1])
        idx, flag = self.HitTest((mousePosX, mousePosY))
        if idx == -1:
            return False
        data = self.GetPyData(idx)
        if data.__class__ == PropProxy:
            entry = VirtualDat.this.getEntry(data.what[0], data.what[1], data.what[2])
            exemplar = entry.exemplar
            img, multi = BuildImageForProp(exemplar)
            tipballoon.SetBalloonIcon(img)
            if multi:
                tipballoon.SetBalloonMessage('Seasonal/Timed prop\n' + os.path.split(entry.fileName)[1])
            else:
                tipballoon.SetBalloonMessage(os.path.split(entry.fileName)[1])
        elif data.__class__ == FamilyProxy:
            catID = data.what
            thisId = idx
            tgi = (0, 0, 0)
            VirtualDat.this.categories[catID].descriptors.sort(key=lambda n: n.name.upper())
            thisDesc = None
            for desc in VirtualDat.this.categories[catID].descriptors:
                if desc.exemplar.entry.tgi[0] != 1697917002:
                    continue
                if desc.exemplar.GetProp(16)[0] != 30 and desc.exemplar.GetProp(16)[0] != 15:
                    continue
                if thisId == 0:
                    tgi = GetTGIForProp(desc)
                    thisDesc = desc
                    break
                thisId -= 1

            img, multi = BuildImageForProp(thisDesc.exemplar)
            tipballoon.SetBalloonIcon(img)
            if multi:
                tipballoon.SetBalloonMessage('Seasonal/Timed prop\n' + os.path.split(thisDesc.exemplar.entry.fileName)[1])
            else:
                tipballoon.SetBalloonMessage(os.path.split(thisDesc.exemplar.entry.fileName)[1])
        elif data.__class__ == BaseProxy or data.__class__ == OverlayProxy:

            def LoadTexForTGI(tgi):
                texEntry = VirtualDat.this.getEntry(2058686020, 159781726, tgi + 4)
                if texEntry is None:
                    return (Image.open(asset_path('other', 'NoPreview.jpg')).resize((128, 128), Image.BICUBIC), 0, '')
                texEntry.read_file(None, True, True)
                nbrLayers, trueAlpha, img, alpha, size = FSHConverter.decodeFSH(texEntry.content)
                nbOfBytes = size[0] * size[1]
                texEntry.content = None
                texEntry.rawContent = None
                fullImage = Image.new('RGB', (128 * nbrLayers, 128))
                for layerIdx in range(nbrLayers):
                    imBmp = Image.frombytes('RGB', size, img[nbOfBytes * 3 * layerIdx:nbOfBytes * 3 * (layerIdx + 1)])
                    if trueAlpha:
                        blank = Image.new('RGB', size, 16777215)
                        alphaLayer = Image.frombytes('L', size, alpha[nbOfBytes * layerIdx:nbOfBytes * (layerIdx + 1)])
                        imBmp = Image.composite(imBmp, blank, alphaLayer)
                    imBmp = imBmp.resize((128, 128), Image.BICUBIC)
                    fullImage.paste(imBmp.convert('RGB'), (128 * layerIdx, 0))
                    draw = ImageDraw.Draw(fullImage)
                    draw.rectangle((128 * layerIdx, 0, 128 * layerIdx + 127, 127), outline=(0,
                                                                                            0,
                                                                                            0))

                return (fullImage, nbrLayers, texEntry.fileName)

            tgi = data.what
            IID = tgi & 61440
            fullImage, nbrLayers, fileName = LoadTexForTGI(tgi)
            if IID in [0, 4096, 8192, 12288]:
                imgs = []
                maxWidth = 0
                nbValid = 0
                for iid in [0, 4096, 8192, 12288]:
                    img, nb, fName = LoadTexForTGI((tgi & 4294905855) + iid)
                    if nb > 0:
                        nbValid += 1
                    imgs.append(img)
                    maxWidth = max(maxWidth, img.size[0])

                if nbValid > 1:
                    fullImage = Image.new(fullImage.mode, (maxWidth, 4 * 128), 0)
                    for i, img in enumerate(imgs):
                        fullImage.paste(img.convert('RGB'), (0, 128 * i))

            image = wx.Image(fullImage.size[0], fullImage.size[1])
            image.SetData(fullImage.convert('RGB').tobytes())
            tipballoon.SetBalloonIcon(image.ConvertToBitmap())
            strMsg = os.path.split(fileName)[1]
            tipballoon.SetBalloonMessage(strMsg)
        else:
            tipballoon.SetBalloonIcon(None)
        return True

    def OnItemListSelected(self, event):
        item = event.GetItem()
        idx = event.GetIndex()

    def SetPyData(self, idx, what):
        self.pyDatas[idx] = what

    def GetPyData(self, idx):
        try:
            return self.pyDatas[idx]
        except Exception:
            return None

        return None

    def Reset(self, il, entries, fnFill, fnPrint, catID=None):
        wx.BeginBusyCursor()
        self.pyDatas = {}
        self.Freeze()
        self.ClearAll()
        self.InsertColumn(0, 'Image')
        self.il = il
        self.SetColumnWidth(0, 10)
        if catID is None:
            fnFill(self, entries, fnPrint)
        else:
            fnFill(self, entries, fnPrint, catID)
        self.SetImageList(self.il, wx.IMAGE_LIST_NORMAL)
        self.Thaw()
        wx.EndBusyCursor()
        return

    def GetSelectedItems(self):
        item = -1
        selection = []
        while 1:
            item = self.GetNextItem(item, wx.LIST_NEXT_ALL, wx.LIST_STATE_SELECTED)
            if item == -1:
                break
            selection.append(item)

        return selection

    def OnBeginDrag(self, event):
        # Must run inside the mouse event that started the drag: wxOSX hands the
        # current NSEvent to the drag session, so a deferred (CallAfter) call
        # finds no mouse event and the drag silently never starts.
        comp = wx.DataObjectComposite()
        dd = treeDnD.DropData()
        for selected in self.GetSelectedItems():
            py = self.GetPyData(selected)
            if py is not None:
                dd.setObject(py)

        comp.Add(dd)
        dropSource = wx.DropSource(self)
        dropSource.SetData(comp)
        dropSource.DoDragDrop(wx.Drag_AllowMove)


class OverlayProxy():

    def __init__(self, texEntry):
        self.what = texEntry.tgi[2] - 3


class BaseProxy():

    def __init__(self, texEntry):
        self.what = texEntry.tgi[2] - 3


def FillListForTex(self, entries, fnPrint):
    for texEntry in entries:
        try:
            idx = VirtualDat.this.overTexEntriesDict[texEntry]
            ProxyClass = OverlayProxy
        except Exception:
            try:
                idx = VirtualDat.this.baseTexEntriesDict[texEntry]
                ProxyClass = BaseProxy
            except Exception:
                continue

        index = self.InsertImageStringItem(self.GetItemCount(), fnPrint(texEntry), idx)
        self.SetItemImage(index, idx, idx)
        self.SetPyData(index, ProxyClass(texEntry))


class PropProxy():

    def __init__(self, desc):
        self.what = desc.exemplar.entry.tgi


class FamilyProxy():

    def __init__(self, familyID):
        self.what = familyID


def FillListForPropsAsFamily(self, entries, fnPrint, catID):
    FillListForProps(self, entries, fnPrint, catID)


def FillListForPropsAsSingle(self, entries, fnPrint):
    FillListForProps(self, entries, fnPrint)


def GetTGIForProp(desc):
    rkt0 = desc.exemplar.GetProp(662775840)
    rkt1 = desc.exemplar.GetProp(662775841)
    rkt3 = desc.exemplar.GetProp(662775843)
    rkt4 = desc.exemplar.GetProp(662775844)
    rkt5 = desc.exemplar.GetProp(662775845)
    tgi = (0, 0, 0)
    if rkt0 and rkt0[0] == 1523640343:
        tgi = tuple(rkt0)
    elif rkt1 and rkt1[0] == 1523640343:
        tgi = tuple(rkt1)
    elif rkt3 and rkt3[0] == 1523640343:
        tgi = tuple(rkt3[0:2] + [rkt3[-1]])
    else:
        if rkt4:
            nbChoices = len(rkt4) // 4
            for cb in range(nbChoices):
                rkt = rkt4[cb * 4:cb * 4 + 4]
                if rkt[0] == 662775841:
                    tgi = tuple(rkt[1:])
                    break

        if rkt5 and rkt5[0] == 1523640343:
            tgi = tuple(rkt5)
    return tgi


def FillListForProps(self, entries, fnPrint, catID=None):
    for desc in entries:
        if desc.exemplar.entry.tgi[0] != 1697917002:
            continue
        if desc.exemplar.GetProp(16)[0] != 30 and desc.exemplar.GetProp(16)[0] != 15:
            continue
        tgi = GetTGIForProp(desc)
        idx = 0
        if tgi != (0, 0, 0):
            # Lazily decode + register this model's thumbnail on first use.
            idx = EnsureStandardModelImage(VirtualDat.this, tgi)

        if idx == -1:
            self.InsertItem(self.GetItemCount(), fnPrint(desc))
        else:
            index = self.InsertImageStringItem(self.GetItemCount(), fnPrint(desc), idx)
            self.SetItemImage(index, idx, idx)
            if catID:
                self.SetPyData(index, FamilyProxy(catID))
            else:
                self.SetPyData(index, PropProxy(desc))


def IsEffectDesc(desc):
    try:
        return (desc.exemplar.entry.tgi[0] == 1697917002 and
                desc.exemplar.GetProp(16)[0] == 30 and
                desc.exemplar.GetProp(VISUAL_EFFECT_NAME_PROP) is not None)
    except Exception:
        return False


def DisplayNameForIcon(entry):
    return '%s' % hex2str(entry.tgi[2])[2:]


def FillListForIcon(self, entries, fnPrint):
    for texEntry in entries:
        if texEntry is not None:
            try:
                if texEntry.content is None:
                    texEntry.read_file(None, True, True)
            except Exception:
                texEntry.read_file(None, True, True)

            cIO = io.BytesIO(texEntry.content)
            pilz = Image.open(cIO).convert('RGB')
            cIO.close()
            image = wx.Image(44 * 4, 44)
            image.SetData(pilz.convert('RGB').tobytes())
            VirtualDat.this.ilIcon.Replace(0, image.ConvertToBitmap())
            index = self.InsertImageStringItem(self.GetItemCount(), fnPrint(texEntry), 0)
            self.SetItemImage(index, 0, 0)

    return


def FillListForNothing(self, entries, fnPrint):
    pass


def DisplayNameForPropsTGI(desc):
    return '%s\n%s' % (hex2str(desc.exemplar.entry.tgi[2])[2:], desc.exemplar.GetProp(32)[0])


def DisplayNameForPropsName(desc):
    return '%s\n%s' % (desc.exemplar.GetProp(32)[0], hex2str(desc.exemplar.entry.tgi[2])[2:])


def DisplayNameForTex(entry):
    return '%s' % hex2str(entry.tgi[2] - 3)[2:]


class LEAssetItem(object):

    def __init__(self, kind, label, sublabel, proxy, source=None, badge=None, extra_text='', hex_id=''):
        self.kind = kind
        self.label = label
        self.sublabel = sublabel
        self.proxy = proxy
        self.source = source
        self.badge = badge or kind
        # Extra free text folded into search (e.g. a family's member names).
        self.extra_text = extra_text
        # Canonical hex instance ID (no 0x prefix), surfaced in tooltip/inspector.
        self.hex_id = hex_id

    @property
    def search_text(self):
        # Cached: ApplyFilters reads this for every item on every keystroke,
        # and none of the inputs change after construction.
        cached = self.__dict__.get('_search_text')
        if cached is not None:
            return cached
        file_name = ''
        try:
            src = self.source
            if hasattr(src, 'fileName'):
                file_name = src.fileName or ''
            elif hasattr(src, 'exemplar'):
                file_name = src.exemplar.entry.fileName or ''
        except Exception:
            file_name = ''
        cached = ('%s %s %s %s %s %s %s' % (self.kind, self.badge, self.label,
                                            self.sublabel, self.hex_id, self.extra_text,
                                            file_name)).lower()
        self.__dict__['_search_text'] = cached
        return cached

    @property
    def sort_label(self):
        cached = self.__dict__.get('_sort_label')
        if cached is None:
            cached = self.label.upper()
            self.__dict__['_sort_label'] = cached
        return cached

    @property
    def type_label(self):
        labels = {
            'base texture': LEXAssetTypeBaseTexture,
            'overlay texture': LEXAssetTypeOverlayTexture,
            'prop': LEXAssetTypeProp,
            'effect': LEXAssetTypeEffect,
            'flora': LEXAssetTypeFlora,
            'family': LEXAssetTypeFamily,
            'icon': LEXAssetTypeIcon,
        }
        return labels.get(self.kind, self.kind)

    @property
    def fav_key(self):
        """Stable identifier for the favorites list (survives rebuilds)."""
        try:
            if self.kind in ('base texture', 'overlay texture'):
                return '%s:%d' % (self.kind, self.source.tgi[2])
            if self.kind in ('prop', 'effect', 'flora'):
                t = self.source.exemplar.entry.tgi
                return '%s:%d-%d-%d' % (self.kind, t[0], t[1], t[2])
            if self.kind == 'family':
                return 'family:%d' % self.source
        except Exception:
            pass
        return '%s:%s' % (self.kind, self.sublabel)

    @property
    def occupant_size(self):
        """(width, height, depth) tuple in metres for prop/flora, else None."""
        if self.kind not in ('prop', 'effect', 'flora'):
            return None
        try:
            size = self.source.exemplar.GetProp(0x27812810)  # Occupant Size
        except Exception:
            return None
        if not size or len(size) < 3:
            return None
        return float(size[0]), float(size[1]), float(size[2])

    @property
    def behavior_dots(self):
        """Tuple of (r,g,b) for each active behaviour, in fixed order.

        Drawn as small corner dots; matches P&P's badge colours.
        """
        cached = self.__dict__.get('_behavior_dots')
        if cached is not None:
            return cached
        flags = ()
        if self.kind in ('prop', 'flora'):
            try:
                ex = self.source.exemplar
                result = []
                nighttime = ex.GetProp(0x49c9c93c)
                if nighttime and nighttime[0]:
                    result.append(BEHAVIOR_DOT_COLOURS["day_night"])
                tod = ex.GetProp(0x4a149631)
                if tod and len(tod) >= 2:
                    result.append(BEHAVIOR_DOT_COLOURS["timed"])
                if (ex.GetProp(0xca7515cc) or ex.GetProp(0x4a764564) or
                        ex.GetProp(0x0a751675)):
                    result.append(BEHAVIOR_DOT_COLOURS["seasonal"])
                rc = ex.GetProp(0x4a751ad5)
                if rc and rc[0] < 100:
                    result.append(BEHAVIOR_DOT_COLOURS["chance"])
                flags = tuple(result)
            except Exception:
                flags = ()
        self.__dict__['_behavior_dots'] = flags
        return flags


class LEAssetThumbnailProvider(object):

    # ATC previews may contain up to 120 source frames.  Keeping a wx.Bitmap
    # for every frame of every asset quickly consumes hundreds of MB.  Sample
    # the visual frames while retaining repeated references in the playback
    # list, which preserves the original playback duration.
    MAX_ANIM_BITMAPS = 30
    MAX_CACHED_ANIMATIONS = 32

    def __init__(self):
        self.cache = {}
        self.state_counts = {}
        self.state_strips = {}
        # Decoded FSH layers are loaded lazily when a texture is hovered. Keep
        # the decoded PIL images so the hover strip does not read/decode the
        # package entry twice.
        self.texture_layers = {}
        # Layer counts are cheap metadata produced by the background texture
        # loader. This lets card painting identify MultiFSHs without opening
        # or decoding package entries on the scroll path.
        self.texture_layer_counts = {}
        # Animated-prop GIF frames, keyed by (gif_path, thumb_size) -> list of
        # thumb-sized wx.Bitmaps. An empty list caches a known failure so a
        # broken GIF isn't reopened every repaint.
        self.anim_cache = {}
        self.thumb_size = 72
        self.placeholder = self._build_placeholder('...')
        # Pending thumbnail loads. The grid rebuilds this via RestrictTo()
        # after every repaint, so a fast scroll never leaves a backlog of
        # off-screen thumbnails queued ahead of the ones now on screen.
        self._queue = []            # keys; the end is processed first
        self._queue_item = {}       # key -> item
        self._queue_cb = {}         # key -> on_loaded callback
        self._draining = False

    def SetThumbSize(self, size):
        """Change the thumbnail edge length and drop now-wrong cached bitmaps."""
        size = int(size)
        if size == self.thumb_size:
            return
        self.thumb_size = size
        self.cache = {}
        self.anim_cache = {}
        self.placeholder = self._build_placeholder('...')

    def _gif_path_for(self, item):
        """Resolve (and cache on the item) the prop's preview GIF path, or None."""
        cached = getattr(item, '_gif_path_cache', _UNSET)
        if cached is _UNSET:
            cached = None
            source = getattr(item, 'source', None)
            exemplar = getattr(source, 'exemplar', None)
            if exemplar is not None and item.kind in ('prop', 'flora', 'effect'):
                try:
                    cached = prop_preview_gif_path(exemplar)
                except Exception:
                    logger.exception('Failed to resolve prop preview GIF')
                    cached = None
            item._gif_path_cache = cached
        return cached

    def AnimationFrames(self, item):
        """Thumb-sized frame bitmaps for an animated prop, or None if not animated.

        Frames are decoded once per (gif, thumb size) and cached. The grid asks
        for these every repaint, so this stays a dict lookup after the first
        decode.
        """
        path = self._gif_path_for(item)
        if not path:
            return None
        cache_key = (path, self.thumb_size)
        frames = self.anim_cache.pop(cache_key, None)
        if frames is None:
            frames = []
            try:
                with Image.open(path) as gif:
                    frame_count = max(1, int(getattr(gif, 'n_frames', 1)))
                    step = max(1, (frame_count + self.MAX_ANIM_BITMAPS - 1) // self.MAX_ANIM_BITMAPS)
                    sampled = {}
                    for frame_idx in range(0, frame_count, step):
                        gif.seek(frame_idx)
                        sampled[frame_idx] = self._bitmap_from_pil(gif.convert('RGB'))
                    # Reuse each sampled bitmap for the source frames it
                    # represents. Playback length and speed remain unchanged.
                    frames = [sampled[(idx // step) * step] for idx in range(frame_count)]
            except Exception:
                logger.exception('Failed to load prop preview GIF %s', path)
                frames = []
            self.anim_cache[cache_key] = frames
            while len(self.anim_cache) > self.MAX_CACHED_ANIMATIONS:
                oldest = next(iter(self.anim_cache))
                self.anim_cache.pop(oldest, None)
        else:
            # Dict insertion order provides a small dependency-free LRU.
            self.anim_cache[cache_key] = frames
        return frames or None

    def _build_placeholder(self, label, size=None):
        size = size or self.thumb_size
        margin = max(4, size // 12)
        inner = size - 2 * margin
        bmp = wx.Bitmap(size, size)
        dc = wx.MemoryDC(bmp)
        dc.SetBackground(wx.Brush(select((232, 235, 238), (48, 52, 56))))
        dc.Clear()
        dc.SetPen(wx.Pen(select((180, 187, 194), (82, 88, 94))))
        dc.SetBrush(wx.Brush(select((245, 247, 249), (58, 62, 68))))
        dc.DrawRoundedRectangle(margin, margin, inner, inner, 6)
        dc.SetTextForeground(select((98, 108, 118), (170, 178, 186)))
        dc.DrawLabel(label, wx.Rect(0, 0, size, size), wx.ALIGN_CENTER)
        dc.SelectObject(wx.NullBitmap)
        return bmp

    def _bitmap_from_pil(self, image, size=None):
        if size is None:
            size = (self.thumb_size, self.thumb_size)
        pil = image.convert('RGB').resize(size, Image.BICUBIC)
        wx_image = wx.Image(pil.size[0], pil.size[1])
        wx_image.SetData(pil.tobytes())
        return wx_image.ConvertToBitmap()

    def _scale_bitmap(self, bmp, size=None):
        if not bmp or not bmp.IsOk():
            return self.placeholder
        if size is None:
            size = (self.thumb_size, self.thumb_size)
        image = bmp.ConvertToImage()
        image = image.Scale(size[0], size[1], wx.IMAGE_QUALITY_HIGH)
        return image.ConvertToBitmap()

    @staticmethod
    def _texture_entry_key(entry):
        try:
            tgi = tuple(entry.tgi)
        except Exception:
            tgi = ()
        return (getattr(entry, 'fileName', ''), tgi, id(entry) if not tgi else None)

    def _cache_texture_layer_count(self, key, count):
        cache = getattr(self, 'texture_layer_counts', None)
        if cache is None:
            cache = {}
            self.texture_layer_counts = cache
        cache[key] = count

    def _texture_layer_images(self, entry, include_all=True):
        """Return ``(layer_count, PIL images)`` for one FSH entry.

        FSHConverter concatenates every equal-sized FSH element in its image
        and alpha buffers. The first image is the normal thumbnail; the
        remaining images are the MultiFSH layers shown by the hover popup.

        Thumbnail fallback only needs the first image. Avoid creating PIL
        objects for every layer while scrolling; the complete layer list is
        decoded and cached when the hover popup asks for it.
        """
        key = self._texture_entry_key(entry)
        if include_all and key in self.texture_layers:
            result = self.texture_layers[key]
            self._cache_texture_layer_count(key, result[0])
            return result
        images = []
        layer_count = 0
        try:
            entry.read_file(None, True, True)
            nbr_layers, true_alpha, img, alpha, size = FSHConverter.decodeFSH(entry.content)
            layer_count = max(1, int(nbr_layers))
            pixels = size[0] * size[1]
            rgb_stride = pixels * 3
            alpha_stride = pixels
            layer_limit = layer_count if include_all else 1
            for layer_idx in range(layer_limit):
                rgb_start = layer_idx * rgb_stride
                rgb_end = rgb_start + rgb_stride
                if rgb_end > len(img):
                    break
                pil = Image.frombytes('RGB', size, img[rgb_start:rgb_end])
                if true_alpha:
                    alpha_start = layer_idx * alpha_stride
                    alpha_end = alpha_start + alpha_stride
                    if alpha_end > len(alpha):
                        break
                    alpha_layer = Image.frombytes('L', size, alpha[alpha_start:alpha_end])
                    pil = Image.composite(pil, Image.new('RGB', size, 0xFFFFFF), alpha_layer)
                images.append(pil)
        except Exception:
            logger.debug('Failed to decode MultiFSH texture %s', getattr(entry, 'tgi', None), exc_info=True)
        finally:
            try:
                entry.content = None
                entry.rawContent = None
            except Exception:
                pass
        result = (layer_count, tuple(images))
        if layer_count:
            self._cache_texture_layer_count(key, layer_count)
        if include_all:
            if len(self.texture_layers) >= 128:
                self.texture_layers.pop(next(iter(self.texture_layers)))
            self.texture_layers[key] = result
        return result

    def _known_texture_layer_count(self, entry):
        key = self._texture_entry_key(entry)
        count_cache = getattr(self, 'texture_layer_counts', {})
        count = count_cache.get(key)
        if count is not None:
            return count
        try:
            count = VirtualDat.this.textureLayerCounts.get(entry)
        except Exception:
            count = None
        if count is not None:
            count = max(1, int(count))
            self._cache_texture_layer_count(key, count)
        return count

    def _texture_bitmap(self, entry, overlay):
        try:
            image_list = VirtualDat.this.ilOver if overlay else VirtualDat.this.ilBase
            idx_map = VirtualDat.this.overTexEntriesDict if overlay else VirtualDat.this.baseTexEntriesDict
            idx = idx_map.get(entry)
            if idx is not None:
                return self._scale_bitmap(image_list.GetBitmap(idx))
        except Exception:
            pass
        _layer_count, images = self._texture_layer_images(entry, include_all=False)
        if not images:
            return self._build_placeholder('!')
        return self._bitmap_from_pil(images[0])

    def _prop_bitmap(self, desc):
        try:
            images = BuildImagesForPropStates(desc.exemplar, 128)
            return self._bitmap_from_pil(images[0])
        except Exception:
            return self._build_placeholder('!')

    def _family_descs(self, cat_id):
        try:
            descs = VirtualDat.this.categories[cat_id].descriptors
        except Exception:
            return []
        usable = []
        for desc in descs:
            try:
                if desc.exemplar.entry.tgi[0] != 1697917002:
                    continue
                if desc.exemplar.GetProp(16)[0] in (30, 15):
                    usable.append(desc)
            except Exception:
                pass
        usable.sort(key=lambda n: n.name.upper())
        return usable

    def _family_images(self, item, size=96):
        images = []
        for desc in self._family_descs(item.source):
            try:
                images.append(BuildImagesForPropStates(desc.exemplar, size)[0])
            except Exception:
                pass
        if not images:
            images.append(Image.open(asset_path('other', 'NoPreview.jpg')).convert('RGB').resize((size, size), Image.BICUBIC))
        return images

    def _family_bitmap(self, item):
        try:
            return self._bitmap_from_pil(self._family_images(item, 128)[0])
        except Exception:
            return self._build_placeholder('F')

    @staticmethod
    def _strip_palette():
        try:
            dark = is_dark()
        except Exception:
            dark = False
        if dark:
            return (45, 48, 52), (80, 86, 92)
        return (255, 255, 255), (190, 195, 200)

    def _prop_state_images(self, item):
        key = self._cache_key(item)
        if key not in self.state_strips:
            images = BuildImagesForPropStates(item.source.exemplar, 96)
            self.state_counts[key] = len(images)
            bg, border = self._strip_palette()
            full = Image.new('RGB', (96 * len(images), 96), bg)
            draw = ImageDraw.Draw(full)
            for idx, img in enumerate(images):
                full.paste(img.convert('RGB'), (96 * idx, 0))
                draw.rectangle((96 * idx, 0, 96 * idx + 95, 95), outline=border)
            self.state_strips[key] = BitmapFromPIL(full)
        return self.state_strips[key]

    def _family_state_images(self, item):
        key = self._cache_key(item)
        if key not in self.state_strips:
            images = self._family_images(item, 80)
            self.state_counts[key] = len(images)
            cols = min(6, max(1, len(images)))
            rows = (len(images) + cols - 1) // cols
            bg, border = self._strip_palette()
            full = Image.new('RGB', (80 * cols, 80 * rows), bg)
            draw = ImageDraw.Draw(full)
            for idx, img in enumerate(images):
                x = idx % cols * 80
                y = idx // cols * 80
                full.paste(img.convert('RGB'), (x, y))
                draw.rectangle((x, y, x + 79, y + 79), outline=border)
            self.state_strips[key] = BitmapFromPIL(full)
        return self.state_strips[key]

    def TextureLayerCount(self, item, resolve=True):
        if item.kind not in ('base texture', 'overlay texture') or item.source is None:
            return 1
        count = self._known_texture_layer_count(item.source)
        if count is not None:
            return count
        if not resolve:
            return 1
        count, _images = self._texture_layer_images(item.source)
        return max(1, count)

    def IsMultiFSH(self, item, resolve=True):
        return self.TextureLayerCount(item, resolve=resolve) > 1

    def MultiLabel(self, item, resolve=True):
        return MULTI_FSH_LABEL if self.IsMultiFSH(item, resolve=resolve) else None

    def TextureWealthLabel(self, item):
        if item.kind not in ('base texture', 'overlay texture') or item.source is None:
            return None
        try:
            return TEXTURE_WEALTH_LABELS.get(int(item.source.tgi[2]) & 0xF000)
        except Exception:
            return None

    def _texture_state_strip(self, item):
        key = self._cache_key(item)
        if key in self.state_strips:
            return self.state_strips[key]
        layer_count, images = self._texture_layer_images(item.source)
        if layer_count <= 1:
            return None
        tile = TEXTURE_STRIP_TILE_SIZE
        bg, border = self._strip_palette()
        full = Image.new('RGB', (tile * layer_count, tile), bg)
        draw = ImageDraw.Draw(full)
        for idx, image in enumerate(images):
            thumb = image.copy()
            thumb.thumbnail((tile - 8, tile - 8), Image.BICUBIC)
            x = idx * tile + (tile - thumb.width) // 2
            y = (tile - thumb.height) // 2
            full.paste(thumb, (x, y))
            draw.rectangle((idx * tile, 0, idx * tile + tile - 1, tile - 1), outline=border)
        self.state_strips[key] = BitmapFromPIL(full)
        return self.state_strips[key]

    def StateCount(self, item):
        if item.kind not in ('prop', 'effect', 'flora', 'family') or item.source is None:
            return 1
        key = self._cache_key(item)
        if key not in self.state_counts:
            try:
                if item.kind == 'family':
                    self.state_counts[key] = len(self._family_descs(item.source))
                else:
                    rkt4 = item.source.exemplar.GetProp(662775844)
                    if rkt4:
                        self.state_counts[key] = max(1, len(rkt4) // 8)
                    else:
                        self.state_counts[key] = 1
            except Exception:
                self.state_counts[key] = 1
        return self.state_counts.get(key, 1)

    def StateStrip(self, item):
        if item.kind in ('base texture', 'overlay texture'):
            try:
                return self._texture_state_strip(item)
            except Exception:
                return None
        if self.StateCount(item) <= 1:
            return None
        try:
            if item.kind == 'family':
                return self._family_state_images(item)
            return self._prop_state_images(item)
        except Exception:
            return None

    def CountLabel(self, item):
        if item.kind == 'family':
            return LEXAssetBrowserMembers
        return LEXAssetBrowserStates

    def _cache_key(self, item):
        return (item.kind, item.sublabel, id(item.source))

    def _build_bitmap(self, item):
        bmp = self.placeholder
        if item.kind == 'base texture':
            bmp = self._texture_bitmap(item.source, False)
        elif item.kind == 'overlay texture':
            bmp = self._texture_bitmap(item.source, True)
        elif item.kind in ('prop', 'flora'):
            bmp = self._prop_bitmap(item.source)
        elif item.kind == 'effect':
            bmp = self._build_placeholder('FX')
        elif item.kind == 'family':
            bmp = self._family_bitmap(item)
        elif item.kind == 'icon':
            bmp = self._build_placeholder('I')
        return bmp

    def _drain(self):
        deadline = time.perf_counter() + _THUMBNAIL_TIMESLICE_SECONDS
        while self._queue:
            key = self._queue.pop()
            item = self._queue_item.pop(key, None)
            on_loaded = self._queue_cb.pop(key, None)
            if item is not None and key not in self.cache:
                try:
                    self.cache[key] = self._build_bitmap(item)
                except Exception:
                    self.cache[key] = self._build_placeholder('!')
                if on_loaded:
                    try:
                        on_loaded(False)
                    except RuntimeError:
                        pass
            if self._queue and time.perf_counter() >= deadline:
                wx.CallAfter(self._drain)
                return
        self._draining = False

    def RestrictTo(self, items):
        """Limit pending loads to *items* (the currently visible cards).

        Called by the grid after every repaint: requests for cards scrolled
        past are dropped, and the queue is ordered so the visible cards
        decode top-to-bottom instead of behind a stale backlog.
        """
        keep = []
        seen = set()
        for it in items:
            key = self._cache_key(it)
            if key in self._queue_item and key not in seen:
                seen.add(key)
                keep.append(key)
                self._queue_item[key] = it
        for key in list(self._queue_item.keys()):
            if key not in seen:
                self._queue_item.pop(key, None)
                self._queue_cb.pop(key, None)
        # _drain() pops from the end, so reverse for top-down decode order.
        self._queue = list(reversed(keep))

    def GetBitmap(self, item, on_loaded=None):
        key = self._cache_key(item)
        if key in self.cache:
            return self.cache[key]
        if on_loaded is not None:
            self._queue_item[key] = item
            self._queue_cb[key] = on_loaded
            if key not in self._queue:
                self._queue.append(key)
            if not self._draining:
                self._draining = True
                wx.CallAfter(self._drain)
        return self.placeholder

    def GetBitmapNow(self, item):
        key = self._cache_key(item)
        if key in self.cache:
            return self.cache[key]
        bmp = self._build_bitmap(item)
        self.cache[key] = bmp
        return bmp


class LEAssetGrid(wx.ScrolledWindow):

    GAP = 10

    def __init__(self, parent, thumbnail_provider, on_select=None, on_context=None, on_activate=None):
        wx.ScrolledWindow.__init__(self, parent, -1, style=wx.BORDER_NONE | wx.VSCROLL)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetScrollRate(0, 24)
        self.thumbnail_provider = thumbnail_provider
        # Card size tracks the thumbnail size; CARD_W/H are derived from it.
        self.THUMB = thumbnail_provider.thumb_size
        self._set_card_metrics()
        self.on_select = on_select
        self.on_context = on_context
        self.on_activate = on_activate
        self.items = []
        self.selected = -1
        self.hovered = -1
        self.drag_start = None
        self.state_popup = None
        # Drives in-tile GIF playback for animated props. Runs only while at
        # least one animated card is on screen (managed in OnPaint), so a folder
        # of static props costs nothing.
        self._anim_timer = wx.Timer(self)
        self._anim_tick = 0
        self._any_anim = False
        self._animated_visible = []
        self.Bind(wx.EVT_TIMER, self.OnAnimTick, self._anim_timer)
        self.Bind(wx.EVT_WINDOW_DESTROY, self.OnDestroy)
        self.Bind(wx.EVT_SHOW, self.OnShow)
        self.Bind(wx.EVT_PAINT, self.OnPaint)
        self.Bind(wx.EVT_SIZE, self.OnSize)
        self.Bind(wx.EVT_LEFT_DOWN, self.OnLeftDown)
        self.Bind(wx.EVT_LEFT_UP, self.OnLeftUp)
        self.Bind(wx.EVT_MOTION, self.OnMotion)
        self.Bind(wx.EVT_LEAVE_WINDOW, self.OnLeaveWindow)
        self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightDown)
        self.Bind(wx.EVT_LEFT_DCLICK, self.OnDoubleClick)

    def SetItems(self, items):
        if self._anim_timer.IsRunning():
            self._anim_timer.Stop()
        self._animated_visible = []
        self.items = items
        self.selected = -1
        self.hovered = -1
        self._hide_state_popup()
        self.Scroll(0, 0)
        self._update_virtual_size()
        self.Refresh(False)

    def _set_card_metrics(self):
        """Derive card width/height from the thumbnail size.

        Small thumbnails drop the badge and sub-label so the card stays a
        tight frame around the image instead of mostly chrome.
        """
        self.compact_cards = self.THUMB < 72
        if self.compact_cards:
            self.CARD_W = self.THUMB + 40
            self.CARD_H = self.THUMB + 42
        else:
            self.CARD_W = self.THUMB + 70
            self.CARD_H = self.THUMB + 88

    def SetThumbSize(self, size):
        """Resize the thumbnails (and the cards that frame them)."""
        self.thumbnail_provider.SetThumbSize(size)
        self.THUMB = self.thumbnail_provider.thumb_size
        self._set_card_metrics()
        self._update_virtual_size()
        self.Refresh(False)

    def _columns(self):
        width = max(1, self.GetClientSize()[0])
        return max(1, (width + self.GAP) // (self.CARD_W + self.GAP))

    def _update_virtual_size(self):
        cols = self._columns()
        rows = (len(self.items) + cols - 1) // cols
        self.SetVirtualSize((max(self.CARD_W, self.GetClientSize()[0]), rows * (self.CARD_H + self.GAP) + self.GAP))

    def OnSize(self, event):
        self._update_virtual_size()
        self.Refresh(False)
        event.Skip()

    def OnAnimTick(self, event):
        """Advance every on-screen animated card to its next GIF frame."""
        if not self.IsShownOnScreen() or not self._animated_visible:
            self._anim_timer.Stop()
            return
        self._anim_tick += 1
        # Animation changes only the thumbnail inside these cards.  Invalidating
        # their client rectangles avoids repainting every static card at 10 Hz.
        for idx in self._animated_visible:
            virtual_rect = self._item_rect(idx)
            x, y = self.CalcScrolledPosition(virtual_rect.x, virtual_rect.y)
            self.RefreshRect(wx.Rect(x, y, virtual_rect.width, virtual_rect.height), False)

    def OnShow(self, event):
        if not event.IsShown():
            self._hide_state_popup()
            if self._anim_timer.IsRunning():
                self._anim_timer.Stop()
        else:
            self.Refresh(False)
        event.Skip()

    def OnDestroy(self, event):
        if event.GetEventObject() is self:
            self._hide_state_popup()
            if self._anim_timer.IsRunning():
                self._anim_timer.Stop()
        event.Skip()

    def _item_rect(self, idx):
        cols = self._columns()
        col = idx % cols
        row = idx // cols
        x = self.GAP + col * (self.CARD_W + self.GAP)
        y = self.GAP + row * (self.CARD_H + self.GAP)
        return wx.Rect(x, y, self.CARD_W, self.CARD_H)

    def _hit_test(self, pos):
        x, y = self.CalcUnscrolledPosition(pos[0], pos[1])
        cols = self._columns()
        col = x // (self.CARD_W + self.GAP)
        row = y // (self.CARD_H + self.GAP)
        idx = int(row * cols + col)
        if idx < 0 or idx >= len(self.items):
            return -1
        if self._item_rect(idx).Contains(x, y):
            return idx
        return -1

    def _shorten(self, dc, text, width):
        if dc.GetTextExtent(text)[0] <= width:
            return text
        ellipsis = '...'
        while text and dc.GetTextExtent(text + ellipsis)[0] > width:
            text = text[:-1]
        return text + ellipsis

    def OnPaint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        self.PrepareDC(dc)
        dc.SetBackground(wx.Brush(wx.SystemSettings.GetColour(wx.SYS_COLOUR_APPWORKSPACE)))
        dc.Clear()
        if not self.items:
            dc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
            dc.DrawLabel(LEXAssetBrowserNoMatches, wx.Rect(0, 20, self.GetClientSize()[0], 30), wx.ALIGN_CENTER)
            return
        view_y = self.CalcUnscrolledPosition(0, 0)[1]
        end_y = view_y + self.GetClientSize()[1]
        cols = self._columns()
        rows = (len(self.items) + cols - 1) // cols
        stride = self.CARD_H + self.GAP
        start_row = max(0, view_y // (self.CARD_H + self.GAP))
        end_row = min(rows, end_y // stride + 1)
        viewport = wx.Rect(0, view_y, self.GetClientSize()[0], self.GetClientSize()[1])
        visible = []
        self._any_anim = False
        self._animated_visible = []
        for row in range(int(start_row), int(end_row)):
            for col in range(cols):
                idx = row * cols + col
                if idx >= len(self.items):
                    break
                rect = self._item_rect(idx)
                if not rect.Intersects(viewport):
                    continue
                if self._draw_card(dc, idx, rect):
                    self._animated_visible.append(idx)
                visible.append(self.items[idx])
        # Drop thumbnail loads for cards no longer on screen so the cards we
        # scrolled TO decode immediately instead of behind a stale backlog.
        self.thumbnail_provider.RestrictTo(visible)
        # Run the animation timer only while an animated card is on screen.
        if self._any_anim and not self._anim_timer.IsRunning():
            self._anim_timer.Start(ATC_PREVIEW_FRAME_MS)
        elif not self._any_anim and self._anim_timer.IsRunning():
            self._anim_timer.Stop()

    def _draw_thumbnail_pill(self, dc, label, x, y, background, foreground):
        """Draw one crisp, theme-aware metadata pill over a thumbnail."""
        font = getattr(self, '_thumbnail_badge_font', None)
        if font is None:
            font = wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL,
                           wx.FONTWEIGHT_BOLD)
            self._thumbnail_badge_font = font
        dc.SetFont(font)
        text_width, _text_height = dc.GetTextExtent(label)
        height = 16 if self.THUMB < 72 else 18
        width = text_width + 10
        rect = wx.Rect(x, y, width, height)
        dc.SetBrush(wx.Brush(background))
        dc.SetPen(wx.Pen(background, 1))
        dc.DrawRoundedRectangle(rect.x, rect.y, rect.width, rect.height, 5)
        dc.SetTextForeground(foreground)
        dc.DrawLabel(label, rect, wx.ALIGN_CENTER)

    def _draw_card(self, dc, idx, rect):
        item = self.items[idx]
        selected = idx == self.selected
        bg, border, text = asset_card_colours(selected)
        dc.SetBrush(wx.Brush(bg))
        dc.SetPen(wx.Pen(border, 2 if selected else 1))
        dc.DrawRoundedRectangle(rect.x, rect.y, rect.width, rect.height, 6)
        # Animated props play their GIF in place; everything else draws the
        # static thumbnail. The current frame comes from a shared tick so all
        # animated cards advance together.
        frames = self.thumbnail_provider.AnimationFrames(item)
        if frames:
            self._any_anim = True
            bmp = frames[self._anim_tick % len(frames)]
        else:
            bmp = self.thumbnail_provider.GetBitmap(item, self.Refresh)
        tx = rect.x + (rect.width - self.THUMB) // 2
        ty = rect.y + 12
        dc.DrawBitmap(bmp, tx, ty, True)
        if item.kind in ('base texture', 'overlay texture'):
            multi_label = self.thumbnail_provider.MultiLabel(item, resolve=False)
            if multi_label:
                self._draw_thumbnail_pill(
                    dc, multi_label, tx + 4, ty + 4,
                    select((39, 120, 126), (50, 130, 137)),
                    wx.Colour(255, 255, 255),
                )
            wealth_label = self.thumbnail_provider.TextureWealthLabel(item)
            if wealth_label:
                pill_height = 16 if self.THUMB < 72 else 18
                self._draw_thumbnail_pill(
                    dc, wealth_label, tx + 4, ty + self.THUMB - pill_height - 4,
                    select((156, 181, 140), (88, 115, 75)),
                    select((20, 36, 24), (255, 255, 255)),
                )
        dots = item.behavior_dots
        if dots:
            radius = 4
            gap = 3
            right = tx + self.THUMB - 4
            cy = ty + 4 + radius
            dc.SetPen(wx.Pen(wx.Colour(255, 255, 255), 1))
            for i, (r, g, b) in enumerate(dots):
                cx = right - radius - i * (2 * radius + gap)
                dc.SetBrush(wx.Brush(wx.Colour(r, g, b)))
                dc.DrawCircle(cx, cy, radius)
        state_count = self.thumbnail_provider.StateCount(item)
        if state_count > 1:
            state_label = str(state_count)
            indicator = wx.Rect(tx + self.THUMB - 22, ty + self.THUMB - 20, 20, 18)
            pill = select((45, 92, 150), (65, 122, 196))
            dc.SetBrush(wx.Brush(pill))
            dc.SetPen(wx.Pen(pill))
            dc.DrawRoundedRectangle(indicator.x, indicator.y, indicator.width, indicator.height, 6)
            dc.SetTextForeground(wx.Colour(255, 255, 255))
            dc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
            dc.DrawLabel(state_label, indicator, wx.ALIGN_CENTER)
        if self.compact_cards:
            # Small cards: just the name under the thumbnail.
            dc.SetTextForeground(text)
            dc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
            dc.DrawLabel(self._shorten(dc, item.label, rect.width - 10),
                         wx.Rect(rect.x + 5, rect.y + 19 + self.THUMB, rect.width - 10, 16),
                         wx.ALIGN_CENTER)
            return bool(frames)
        muted_text = text if selected else wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
        badge_rect = wx.Rect(rect.x + 10, rect.y + 19 + self.THUMB, rect.width - 20, 18)
        dc.SetBrush(wx.Brush(select((238, 241, 244), (55, 59, 64))))
        dc.SetPen(wx.Pen(select((220, 224, 228), (78, 84, 90))))
        dc.DrawRoundedRectangle(badge_rect.x, badge_rect.y, badge_rect.width, badge_rect.height, 5)
        dc.SetTextForeground(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT) if selected else muted_text)
        dc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        dc.DrawLabel(self._shorten(dc, item.badge, badge_rect.width - 8), badge_rect.Deflate(4, 0), wx.ALIGN_CENTER)
        dc.SetTextForeground(text)
        dc.SetFont(wx.Font(9, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        dc.DrawLabel(self._shorten(dc, item.label, rect.width - 18), wx.Rect(rect.x + 9, rect.y + 44 + self.THUMB, rect.width - 18, 18), wx.ALIGN_CENTER)
        dc.SetTextForeground(muted_text)
        dc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        dc.DrawLabel(self._shorten(dc, item.sublabel, rect.width - 18), wx.Rect(rect.x + 9, rect.y + 65 + self.THUMB, rect.width - 18, 18), wx.ALIGN_CENTER)
        return bool(frames)

    def OnLeftDown(self, event):
        self._hide_state_popup()
        self.SetFocus()
        idx = self._hit_test(event.GetPosition())
        if idx != -1:
            self.selected = idx
            self.drag_start = event.GetPosition()
            if self.on_select:
                self.on_select(self.items[idx])
            self.Refresh(False)
        event.Skip()

    def OnLeftUp(self, event):
        self.drag_start = None
        event.Skip()

    def OnRightDown(self, event):
        self._hide_state_popup()
        self.SetFocus()
        idx = self._hit_test(event.GetPosition())
        if idx != -1:
            self.selected = idx
            if self.on_select:
                self.on_select(self.items[idx])
            self.Refresh(False)
            if self.on_context:
                self.on_context(self.items[idx])
        event.Skip()

    def OnDoubleClick(self, event):
        idx = self._hit_test(event.GetPosition())
        if idx != -1 and self.on_activate:
            self.on_activate(self.items[idx])
        event.Skip()

    def _card_tooltip_rows(self, item):
        """Build the popup content as a list of rows.

        Each row is either ('span', text, bold) for a full-width line or
        ('pair', label, value) for a bold-label / plain-value two-column row.
        """
        rows = [('span', item.label, True), ('span', item.type_label, False)]
        multi_label = self.thumbnail_provider.MultiLabel(item)
        if multi_label:
            rows.append(('span', multi_label, True))
        hex_id = getattr(item, 'hex_id', '')
        if hex_id and hex_id != item.label:
            rows.append(('span', '0x' + hex_id, False))
        file_name = ''
        try:
            source = item.source
            fn = getattr(source, 'fileName', None)
            if fn is None and hasattr(source, 'exemplar'):
                fn = source.exemplar.entry.fileName
            if fn:
                file_name = os.path.split(fn)[1]
        except Exception:
            pass
        if item.sublabel and item.sublabel != item.label and item.sublabel != file_name:
            rows.append(('span', item.sublabel, False))
        size = item.occupant_size
        if size:
            rows.append(('pair', LEXInspectorSize + ':', '%.1f x %.1f x %.1f m' % size))
        rows.extend(self._prop_behavior_rows(item))
        if file_name and file_name != item.label:
            rows.append(('span', file_name, False))
        return rows

    def _prop_behavior_rows(self, item):
        if item.kind not in ('prop', 'flora') or item.source is None:
            return []
        try:
            ex = item.source.exemplar
        except AttributeError:
            return []
        family_ids = ex.GetProp(0x27812870) or ()      # Building/prop Family
        nighttime = ex.GetProp(0x49c9c93c)             # Nighttime State Change
        time_of_day = ex.GetProp(0x4a149631)           # Prop Time of Day
        date_start = ex.GetProp(0xca7515cc)            # Simulator Date Start
        date_duration = ex.GetProp(0x4a764564)         # Simulator Date Duration
        date_interval = ex.GetProp(0x0a751675)         # Simulator Date Interval
        random_chance = ex.GetProp(0x4a751ad5)         # Prop Random Chance

        has_day_night = bool(nighttime and nighttime[0])
        has_timed = bool(time_of_day and len(time_of_day) >= 2)
        has_seasonal = bool(date_start or date_duration or date_interval)
        chance = random_chance[0] if random_chance else None

        rows = []
        if family_ids:
            header = LEXTooltipMemberOfFamily if len(family_ids) == 1 \
                else LEXTooltipMemberOfFamilies.format(len(family_ids))
            rows.append(('span', header + ':', True))
            for fid in family_ids:
                name = ''
                try:
                    cat = VirtualDat.this.categories.get(fid)
                    if cat is not None:
                        name = cat.Name or ''
                except Exception:
                    pass
                bullet = '  - %s (0x%08X)' % (name, fid) if name else '  - 0x%08X' % fid
                rows.append(('span', bullet, False))

        dot_rows = []
        if has_day_night:
            dot_rows.append(('dot', BEHAVIOR_DOT_COLOURS['day_night'], LEXTooltipDayNight))
        if has_timed:
            dot_rows.append(('dot', BEHAVIOR_DOT_COLOURS['timed'], LEXTooltipTimed))
        if has_seasonal:
            dot_rows.append(('dot', BEHAVIOR_DOT_COLOURS['seasonal'], LEXTooltipSeasonal))
        if chance is not None and chance < 100:
            dot_rows.append(('dot', BEHAVIOR_DOT_COLOURS['chance'],
                             '%s %d%%' % (LEXTooltipSpawnChance, chance)))
        if dot_rows:
            rows.append(('span', LEXTooltipBehavior + ':', True))
            rows.extend(dot_rows)
        else:
            rows.append(('pair', LEXTooltipBehavior + ':', LEXTooltipStatic))

        if has_timed:
            rows.append(('pair', LEXTooltipVisibleBetween + ':',
                         '%s-%s' % (_fmt_hour(time_of_day[0]), _fmt_hour(time_of_day[1]))))
        if date_start and len(date_start) >= 2:
            rows.append(('pair', LEXTooltipStartsOn + ':',
                         _fmt_date(date_start[0], date_start[1])))
        if date_duration:
            n = int(date_duration[0])
            unit = LEXTooltipDayUnit if n == 1 else LEXTooltipDaysUnit
            rows.append(('pair', LEXTooltipStaysFor + ':', '%d %s' % (n, unit)))
        if date_interval and int(date_interval[0]) > 0:
            n = int(date_interval[0])
            unit = LEXTooltipDayUnit if n == 1 else LEXTooltipDaysUnit
            rows.append(('pair', LEXTooltipRepeatsEvery + ':', '%d %s' % (n, unit)))
        if chance is not None and chance < 100:
            rows.append(('pair', LEXTooltipSpawnChance + ':', '%d%%' % chance))
        return rows

    def OnMotion(self, event):
        idx = self._hit_test(event.GetPosition())
        if event.LeftIsDown() or event.Dragging():
            # Never let the hover card appear mid-gesture: it would land under
            # the cursor while the user is dragging a card out of the grid.
            self.hovered = idx
            self._hide_state_popup()
        elif idx != self.hovered:
            self.hovered = idx
            self.UnsetToolTip()
            if idx == -1:
                self._hide_state_popup()
            else:
                self._show_state_popup(idx, event.GetPosition())
        if not event.Dragging() or not event.LeftIsDown() or self.drag_start is None:
            event.Skip()
            return
        if abs(event.GetX() - self.drag_start.x) < 5 and abs(event.GetY() - self.drag_start.y) < 5:
            event.Skip()
            return
        idx = self.selected
        self.drag_start = None
        if idx < 0 or idx >= len(self.items):
            event.Skip()
            return
        comp = wx.DataObjectComposite()
        dd = treeDnD.DropData()
        dd.setObject(self.items[idx].proxy)
        comp.Add(dd)
        dropSource = wx.DropSource(self)
        dropSource.SetData(comp)
        dropSource.DoDragDrop(wx.Drag_AllowMove)
        event.Skip()

    def OnLeaveWindow(self, event):
        self.hovered = -1
        self._hide_state_popup()
        event.Skip()

    def _hide_state_popup(self):
        if self.state_popup is not None:
            try:
                self.state_popup.Destroy()
            except RuntimeError:
                pass
            self.state_popup = None

    def _show_state_popup(self, idx, pos):
        self._hide_state_popup()
        if idx < 0 or idx >= len(self.items):
            return
        item = self.items[idx]
        strip = self.thumbnail_provider.StateStrip(item)
        rows = self._card_tooltip_rows(item)
        if not rows and strip is None:
            return
        # Deliberately a plain PopupWindow, not a PopupTransientWindow: the
        # transient variant grabs the mouse capture while it is up, which on
        # macOS swallows the press that starts a drag out of the grid. We hide
        # it ourselves from motion/leave/click, so we don't need its dismissal.
        popup = wx.PopupWindow(self, wx.BORDER_SIMPLE)
        panel = wx.Panel(popup, -1)
        outer = wx.BoxSizer(wx.VERTICAL)
        if rows:
            grid = wx.GridBagSizer(vgap=2, hgap=8)
            for row_idx, entry in enumerate(rows):
                if entry[0] == 'span':
                    _, text, bold = entry
                    st = wx.StaticText(panel, -1, text)
                    if bold:
                        f = st.GetFont()
                        f.SetWeight(wx.FONTWEIGHT_BOLD)
                        st.SetFont(f)
                    grid.Add(st, pos=(row_idx, 0), span=(1, 2), flag=wx.ALIGN_LEFT)
                elif entry[0] == 'dot':
                    _, colour, text = entry
                    line = wx.BoxSizer(wx.HORIZONTAL)
                    bullet = wx.StaticText(panel, -1, '●')
                    bullet.SetForegroundColour(wx.Colour(*colour))
                    line.Add(bullet, 0, wx.RIGHT, 4)
                    line.Add(wx.StaticText(panel, -1, text), 0)
                    grid.Add(line, pos=(row_idx, 0), span=(1, 2), flag=wx.ALIGN_LEFT)
                else:  # 'pair'
                    _, label, value = entry
                    lab = wx.StaticText(panel, -1, label)
                    f = lab.GetFont()
                    f.SetWeight(wx.FONTWEIGHT_BOLD)
                    lab.SetFont(f)
                    val = wx.StaticText(panel, -1, value)
                    grid.Add(lab, pos=(row_idx, 0), flag=wx.ALIGN_LEFT)
                    grid.Add(val, pos=(row_idx, 1), flag=wx.ALIGN_LEFT)
            outer.Add(grid, 0, wx.ALL, 6)
        if strip is not None:
            outer.Add(wx.StaticBitmap(panel, -1, strip), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        panel.SetSizer(outer)
        outer.Fit(panel)
        popup_size = panel.GetBestSize()
        popup.SetSize(popup_size)
        screen_pos = self.ClientToScreen((pos.x + 16, pos.y + 18))
        disp_idx = wx.Display.GetFromPoint(screen_pos)
        if disp_idx != wx.NOT_FOUND:
            area = wx.Display(disp_idx).GetClientArea()
            px = min(screen_pos.x, area.GetRight() - popup_size.width - 4)
            py = min(screen_pos.y, area.GetBottom() - popup_size.height - 4)
            screen_pos = wx.Point(max(area.GetLeft() + 4, px), max(area.GetTop() + 4, py))
        popup.Position(screen_pos, (0, 0))
        popup.Show()
        self.state_popup = popup


class LEAssetList(wx.ListCtrl):

    def __init__(self, parent, on_select=None, on_context=None, on_activate=None):
        wx.ListCtrl.__init__(self, parent, -1, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL | wx.BORDER_NONE)
        self.items = []
        self.on_select = on_select
        self.on_context = on_context
        self.on_activate = on_activate
        self.InsertColumn(0, LEXInspectorName)
        self.InsertColumn(1, LEXInspectorType)
        self.InsertColumn(2, LEXInspectorID)
        self.SetColumnWidth(0, 190)
        self.SetColumnWidth(1, 95)
        self.SetColumnWidth(2, 95)
        self.Bind(wx.EVT_LIST_ITEM_SELECTED, self.OnSelected)
        self.Bind(wx.EVT_LIST_BEGIN_DRAG, self.OnBeginDrag)
        self.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self.OnRightClick)
        self.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.OnActivated)

    def SetItems(self, items):
        self.items = items
        self.SetItemCount(len(items))
        self.Refresh(False)

    def OnGetItemText(self, item, col):
        if item < 0 or item >= len(self.items):
            return ''
        asset = self.items[item]
        if col == 0:
            return asset.label
        if col == 1:
            return asset.type_label
        return getattr(asset, 'hex_id', '') or asset.sublabel

    def OnSelected(self, event):
        idx = event.GetIndex()
        if self.on_select and 0 <= idx < len(self.items):
            self.on_select(self.items[idx])

    def OnRightClick(self, event):
        idx = event.GetIndex()
        if self.on_context and 0 <= idx < len(self.items):
            self.on_context(self.items[idx])

    def OnActivated(self, event):
        idx = event.GetIndex()
        if self.on_activate and 0 <= idx < len(self.items):
            self.on_activate(self.items[idx])

    def OnBeginDrag(self, event):
        idx = event.GetIndex()
        if idx < 0 or idx >= len(self.items):
            return
        comp = wx.DataObjectComposite()
        dd = treeDnD.DropData()
        dd.setObject(self.items[idx].proxy)
        comp.Add(dd)
        dropSource = wx.DropSource(self)
        dropSource.SetData(comp)
        dropSource.DoDragDrop(wx.Drag_AllowMove)


class LEAssetBrowserPanel(wx.Panel):

    THUMB_STEPS = [56, 72, 96, 120]
    KIND_FILTERS = (
        'all',
        'textures',
        'base_textures',
        'overlay_textures',
        'props',
        'effects',
        'flora',
        'families',
    )
    KIND_ORDER = {
        'base texture': 0,
        'overlay texture': 1,
        'prop': 2,
        'effect': 3,
        'flora': 4,
        'family': 5,
    }

    def __init__(self, parent, editor):
        wx.Panel.__init__(self, parent, -1)
        self.editor = editor
        settings = load_lot_editor()
        self.scope = str(settings.get('AssetScope', 'lot'))
        if self.scope not in ('lot', 'library', 'favorites'):
            self.scope = 'lot'
        self.kind_filter = str(settings.get('AssetFilter', 'all'))
        if self.kind_filter not in ('all', 'textures', 'base_textures', 'overlay_textures', 'props', 'effects', 'flora', 'families'):
            self.kind_filter = 'all'
        self.sort_key = str(settings.get('AssetSort', 'name'))
        if self.sort_key not in ('name', 'type', 'id'):
            self.sort_key = 'name'
        self.sort_ascending = bool(settings.get('AssetSortAscending', True))
        self.favorites = set(str(k) for k in (settings.get('Favorites') or []))
        raw_groups = settings.get('AssetGroups') or {}
        self.groups = {
            str(name): set(str(k) for k in (keys or []))
            for name, keys in raw_groups.items()
            if str(name).strip()
        }
        self.active_group = ''
        self.all_items = []
        self._items_by_kind = {}
        self._filtered_items = []
        self._selected_item = None
        # (fingerprint, items) for the last library-scope build; see _build_items.
        self._library_cache = None
        self.thumbnail_provider = LEAssetThumbnailProvider()
        self.thumbnail_provider.SetThumbSize(int(settings.get('ThumbSize', 72)))
        root = wx.BoxSizer(wx.VERTICAL)
        header = wx.BoxSizer(wx.HORIZONTAL)
        title = wx.StaticText(self, -1, LEXAssetBrowserAssets)
        title.SetFont(wx.Font(11, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        header.Add(title, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.count_label = wx.StaticText(self, -1, '')
        header.Add(self.count_label, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(header, 0, wx.EXPAND | wx.ALL, 10)
        self.search = wx.SearchCtrl(self, -1, style=wx.TE_PROCESS_ENTER)
        self.search.ShowSearchButton(True)
        self.search.ShowCancelButton(True)
        self.search.SetDescriptiveText(LEXAssetBrowserSearchHint)
        root.Add(self.search, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        scopes = wx.BoxSizer(wx.HORIZONTAL)
        self.scope_buttons = {}
        scope_specs = [
            ('lot', LEXAssetBrowserCurrentLot, 'building-community'),
            ('library', LEXAssetBrowserLibrary, 'library'),
            ('favorites', LEXAssetBrowserFavorites, 'star'),
        ]
        for idx, (scope, label, icon) in enumerate(scope_specs):
            btn = wx.ToggleButton(self, -1, label)
            set_button_icon(btn, icon)
            btn.Bind(wx.EVT_TOGGLEBUTTON, lambda evt, value=scope: self.SetScope(value))
            self.scope_buttons[scope] = btn
            scopes.Add(btn, 1, wx.RIGHT if idx < len(scope_specs) - 1 else 0, 4)
        root.Add(scopes, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.group_bar = wx.Panel(self, -1)
        group_row = wx.BoxSizer(wx.HORIZONTAL)
        self.group_choice = wx.Choice(self.group_bar, -1, choices=[LEXAssetBrowserAllFavorites])
        self.group_choice.SetSelection(0)
        group_row.Add(self.group_choice, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.group_add_btn = icon_button(self.group_bar, 'plus', LEXAssetBrowserNewGroup)
        group_row.Add(self.group_add_btn, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 2)
        self.group_del_btn = icon_button(self.group_bar, 'trash', LEXAssetBrowserDeleteGroup)
        group_row.Add(self.group_del_btn, 0, wx.ALIGN_CENTER_VERTICAL)
        self.group_bar.SetSizer(group_row)
        root.Add(self.group_bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.group_choice.Bind(wx.EVT_CHOICE, self.OnGroupChoice)
        self.group_add_btn.Bind(wx.EVT_BUTTON, self.OnNewGroup)
        self.group_del_btn.Bind(wx.EVT_BUTTON, self.OnDeleteGroup)
        self._sync_group_choices()
        filters = wx.BoxSizer(wx.HORIZONTAL)
        self.filter_choice = wx.Choice(self, -1, choices=[
            LEXAssetBrowserAll,
            LEXAssetBrowserTextures,
            LETreeBaseTextures,
            LETreeOverlayTextures,
            LEXAssetBrowserProps,
            LEXAssetBrowserEffects,
            LETreeFlora,
            LEXAssetBrowserFamilies,
        ])
        self.filter_choice.SetSelection(['all', 'textures', 'base_textures', 'overlay_textures', 'props', 'effects', 'flora', 'families'].index(self.kind_filter))
        filters.Add(self.filter_choice, 1, wx.ALIGN_CENTER_VERTICAL)
        self.sort_choice = wx.Choice(self, -1, choices=[
            LEXAssetBrowserSortName,
            LEXAssetBrowserSortType,
            LEXAssetBrowserSortId,
        ])
        self.sort_choice.SetSelection(['name', 'type', 'id'].index(self.sort_key))
        self.sort_choice.SetToolTip(LEXAssetBrowserSortBy)
        filters.Add(self.sort_choice, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        self.sort_direction = icon_toggle_button(self, 'sort-ascending', LEXAssetBrowserSortDescending)
        self.sort_direction.SetValue(not self.sort_ascending)
        filters.Add(self.sort_direction, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        root.Add(filters, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        view_row = wx.BoxSizer(wx.HORIZONTAL)
        self.presentation = icon_toggle_button(self, 'list', LEXAssetBrowserCompact)
        view_row.Add(self.presentation, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.plop_toggle = icon_toggle_button(self, 'plus', LEXAssetBrowserPlopMode)
        self.plop_toggle.Enable(False)
        view_row.Add(self.plop_toggle, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        thumb_size = int(settings.get('ThumbSize', 72))
        thumb_idx = min(range(len(self.THUMB_STEPS)),
                        key=lambda i: abs(self.THUMB_STEPS[i] - thumb_size))
        self.thumb_slider = wx.Slider(self, -1, thumb_idx, 0, len(self.THUMB_STEPS) - 1,
                                      size=(90, -1))
        self.thumb_slider.SetToolTip(LEXAssetBrowserThumbSize)
        view_row.Add(self.thumb_slider, 1, wx.ALIGN_CENTER_VERTICAL)
        root.Add(view_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.grid = LEAssetGrid(self, self.thumbnail_provider, self._on_grid_select,
                                self._on_context, self._on_activate)
        self.list = LEAssetList(self, self._on_grid_select, self._on_context, self._on_activate)
        root.Add(self.grid, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        root.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        self.list.Hide()
        self.SetSizer(root)
        self.search.Bind(wx.EVT_TEXT, self.OnSearch)
        self.filter_choice.Bind(wx.EVT_CHOICE, self.OnFilter)
        self.sort_choice.Bind(wx.EVT_CHOICE, self.OnSort)
        self.sort_direction.Bind(wx.EVT_TOGGLEBUTTON, self.OnSortDirection)
        self.presentation.Bind(wx.EVT_TOGGLEBUTTON, self.OnPresentation)
        self.plop_toggle.Bind(wx.EVT_TOGGLEBUTTON, self.OnPlopToggle)
        self.thumb_slider.Bind(wx.EVT_SLIDER, self.OnThumbSize)
        self._debounce = None
        self._destroyed = False
        self.Bind(wx.EVT_WINDOW_DESTROY, self.OnDestroy)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_panel_click)
        self.search.SetValue(str(settings.get('AssetSearch', '')))
        compact = bool(settings.get('AssetCompact', False))
        self.presentation.SetValue(compact)
        self.OnPresentation(None)
        self.OnSortDirection(None)
        self.SetScope(self.scope)

    def GetState(self):
        return {
            'AssetScope': self.scope,
            'AssetFilter': self.kind_filter,
            'AssetSort': self.sort_key,
            'AssetSortAscending': self.sort_ascending,
            'AssetSearch': self.search.GetValue(),
            'AssetCompact': bool(self.presentation.GetValue()),
            'Favorites': sorted(self.favorites),
            'AssetGroups': {name: sorted(keys) for name, keys in sorted(self.groups.items())},
            'ThumbSize': self.grid.THUMB,
        }

    def OnThumbSize(self, event):
        self.grid.SetThumbSize(self.THUMB_STEPS[self.thumb_slider.GetValue()])

    def _on_context(self, item):
        is_fav = item.fav_key in self.favorites
        menu = wx.Menu()
        plop_entry = menu.Append(-1, LEXAssetBrowserPlopItem)

        def start_plop(evt):
            self._selected_item = item
            self.plop_toggle.Enable(True)
            self.plop_toggle.SetValue(True)
            if hasattr(self.editor, 'StartPlopMode'):
                self.editor.StartPlopMode(item)

        menu.Bind(wx.EVT_MENU, start_plop, plop_entry)
        menu.AppendSeparator()
        entry = menu.Append(-1, LEXAssetRemoveFavorite if is_fav else LEXAssetAddFavorite)

        def toggle(evt):
            if is_fav:
                self.favorites.discard(item.fav_key)
            else:
                self.favorites.add(item.fav_key)
            if hasattr(self.editor, 'SaveEditorState'):
                self.editor.SaveEditorState()
            self.RefreshAssets()

        menu.Bind(wx.EVT_MENU, toggle, entry)
        group_menu = wx.Menu()
        for group_name in sorted(self.groups, key=str.casefold):
            in_group = item.fav_key in self.groups[group_name]
            g_item = group_menu.AppendCheckItem(-1, group_name)
            g_item.Check(in_group)

            def toggle_group(evt, name=group_name, present=in_group):
                if present:
                    self.groups[name].discard(item.fav_key)
                else:
                    self.groups[name].add(item.fav_key)
                if hasattr(self.editor, 'SaveEditorState'):
                    self.editor.SaveEditorState()
                if self.scope == 'favorites':
                    self.RefreshAssets()

            group_menu.Bind(wx.EVT_MENU, toggle_group, g_item)
        if self.groups:
            group_menu.AppendSeparator()
        new_group_item = group_menu.Append(-1, LEXAssetBrowserNewGroup)

        def create_and_add(evt):
            name = self._prompt_new_group()
            if name:
                self.groups.setdefault(name, set()).add(item.fav_key)
                self._sync_group_choices()
                if hasattr(self.editor, 'SaveEditorState'):
                    self.editor.SaveEditorState()
                if self.scope == 'favorites':
                    self.RefreshAssets()

        group_menu.Bind(wx.EVT_MENU, create_and_add, new_group_item)
        menu.AppendSubMenu(group_menu, LEXAssetBrowserGroupsMenu)
        self.PopupMenu(menu)
        menu.Destroy()

    def _sync_group_choices(self):
        names = sorted(self.groups, key=str.casefold)
        self._group_names = names
        choices = [LEXAssetBrowserAllFavorites] + names
        self.group_choice.Set(choices)
        if self.active_group in self.groups:
            self.group_choice.SetSelection(names.index(self.active_group) + 1)
        else:
            self.active_group = ''
            self.group_choice.SetSelection(0)
        self.group_del_btn.Enable(bool(self.active_group))

    def _prompt_new_group(self):
        name = wx.GetTextFromUser(
            LEXAssetBrowserNewGroupPrompt,
            LEXAssetBrowserNewGroupTitle,
            '',
            self,
        ).strip()
        return name

    def OnGroupChoice(self, event):
        idx = self.group_choice.GetSelection()
        if idx <= 0 or idx - 1 >= len(self._group_names):
            self.active_group = ''
        else:
            self.active_group = self._group_names[idx - 1]
        self.group_del_btn.Enable(bool(self.active_group))
        self.RefreshAssets()

    def OnNewGroup(self, event):
        name = self._prompt_new_group()
        if not name:
            return
        self.groups.setdefault(name, set())
        self.active_group = name
        self._sync_group_choices()
        if hasattr(self.editor, 'SaveEditorState'):
            self.editor.SaveEditorState()
        self.RefreshAssets()

    def OnDeleteGroup(self, event):
        if not self.active_group or self.active_group not in self.groups:
            return
        answer = wx.MessageBox(
            LEXAssetBrowserDeleteGroupConfirm % self.active_group,
            LEXAssetBrowserDeleteGroup,
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if answer != wx.YES:
            return
        self.groups.pop(self.active_group, None)
        self.active_group = ''
        self._sync_group_choices()
        if hasattr(self.editor, 'SaveEditorState'):
            self.editor.SaveEditorState()
        self.RefreshAssets()

    def RefreshAssets(self):
        self.all_items = self._build_items()
        self._sort_items()
        self.ApplyFilters()

    def _sort_items(self):
        if self.sort_key == 'type':
            key = lambda item: (self.KIND_ORDER.get(item.kind, 99), item.sort_label)
        elif self.sort_key == 'id':
            key = lambda item: self._sort_hex_value(item.hex_id)
        else:
            key = lambda item: item.sort_label
        self.all_items.sort(key=key, reverse=not self.sort_ascending)
        buckets = {k: [] for k in self.KIND_FILTERS}
        buckets['all'] = self.all_items
        kind_to_bucket = {
            'base texture': 'base_textures',
            'overlay texture': 'overlay_textures',
            'prop': 'props',
            'effect': 'effects',
            'flora': 'flora',
            'family': 'families',
        }
        for item in self.all_items:
            bucket = kind_to_bucket.get(item.kind)
            if bucket is not None:
                buckets[bucket].append(item)
                if bucket in ('base_textures', 'overlay_textures'):
                    buckets['textures'].append(item)
        self._items_by_kind = buckets

    @staticmethod
    def _sort_hex_value(hex_id):
        try:
            return int(hex_id, 16)
        except (TypeError, ValueError):
            return -1

    def SetScope(self, scope):
        self.scope = scope
        for key, btn in self.scope_buttons.items():
            btn.SetValue(key == scope)
        if hasattr(self, 'group_bar'):
            self.group_bar.Show(scope == 'favorites')
            self.Layout()
        self.RefreshAssets()

    def OnSearch(self, event):
        if self._destroyed:
            return
        if self._debounce:
            self._debounce.Stop()
        self._debounce = wx.CallLater(120, self.ApplyFilters)

    def OnDestroy(self, event):
        if event.GetEventObject() is self:
            self._destroyed = True
            if self._debounce:
                self._debounce.Stop()
                self._debounce = None
        event.Skip()

    def _on_panel_click(self, event):
        """Transfer focus to grid/list when clicking on empty areas of the panel."""
        child = wx.FindWindowAtPoint(self.ClientToScreen(event.GetPosition()))
        if child is None or child is self:
            control = self.grid if self.grid.IsShown() else self.list
            if control.IsShown():
                control.SetFocus()
        event.Skip()

    def OnFilter(self, event):
        self.kind_filter = self.KIND_FILTERS[self.filter_choice.GetSelection()]
        self.ApplyFilters()

    def SetKindFilter(self, kind):
        if kind not in self.KIND_FILTERS or self.kind_filter == kind:
            return
        self.kind_filter = kind
        self.filter_choice.SetSelection(self.KIND_FILTERS.index(kind))
        self.ApplyFilters()

    def OnSort(self, event):
        keys = ['name', 'type', 'id']
        self.sort_key = keys[self.sort_choice.GetSelection()]
        self._sort_items()
        self.ApplyFilters()

    def OnSortDirection(self, event):
        self.sort_ascending = not self.sort_direction.GetValue()
        icon = 'sort-ascending' if self.sort_ascending else 'sort-descending'
        tooltip = LEXAssetBrowserSortDescending if self.sort_ascending else LEXAssetBrowserSortAscending
        self.sort_direction.SetBitmap(icon_bundle(icon))
        self.sort_direction.SetToolTip(tooltip)
        self._sort_items()
        self.ApplyFilters()

    def OnPresentation(self, event):
        compact = self.presentation.GetValue()
        label = LEXAssetBrowserGrid if compact else LEXAssetBrowserCompact
        icon = 'layout-grid' if compact else 'list'
        self.presentation.SetBitmap(icon_bundle(icon))
        self.presentation.SetToolTip(label)
        self.grid.Show(not compact)
        self.list.Show(compact)
        self.thumb_slider.Show(not compact)
        if compact:
            self.list.SetItems(self._filtered_items)
        else:
            self.grid.SetItems(self._filtered_items)
        self.Layout()

    def OnPlopToggle(self, event):
        if self.plop_toggle.GetValue():
            if self._selected_item is not None and hasattr(self.editor, 'StartPlopMode'):
                self.editor.StartPlopMode(self._selected_item)
            else:
                self.plop_toggle.SetValue(False)
        elif hasattr(self.editor, 'CancelPlopMode'):
            self.editor.CancelPlopMode()

    def SetPlopActive(self, active):
        if hasattr(self, 'plop_toggle'):
            self.plop_toggle.SetValue(bool(active))

    def _on_grid_select(self, item):
        self._selected_item = item
        if hasattr(self, 'plop_toggle'):
            self.plop_toggle.Enable(item is not None)
        if hasattr(self.editor, 'UpdateAssetInspector'):
            self.editor.UpdateAssetInspector(item)
        if self.plop_toggle.GetValue() and item is not None and hasattr(self.editor, 'StartPlopMode'):
            self.editor.StartPlopMode(item)

    def _on_activate(self, item):
        """Double-click / Enter: drop the asset at the centre of the lot."""
        if hasattr(self.editor, 'PlaceAssetCentered'):
            self.editor.PlaceAssetCentered(item.proxy)

    def _texture_item(self, entry, overlay):
        iid = entry.tgi[2] - 3
        hex_id = hex2str(iid)[2:]
        kind = 'overlay texture' if overlay else 'base texture'
        badge = LEXAssetBrowserOverlayBadge if overlay else LEXAssetBrowserBaseBadge
        return LEAssetItem(kind, hex_id, os.path.split(entry.fileName)[1],
                           OverlayProxy(entry) if overlay else BaseProxy(entry), entry, badge,
                           hex_id=hex_id)

    def _prop_item(self, desc, flora=False, effect=False):
        name = desc.exemplar.GetProp(32)
        hex_id = hex2str(desc.exemplar.entry.tgi[2])[2:]
        label = name[0] if name else hex_id
        file_name = desc.exemplar.entry.fileName
        sublabel = os.path.split(file_name)[1] if file_name else ''
        kind = 'flora' if flora else 'effect' if effect else 'prop'
        badge = LEXAssetBrowserFloraBadge if flora else LEXAssetBrowserEffectBadge if effect else LEXAssetBrowserPropBadge
        return LEAssetItem(kind, label, sublabel, PropProxy(desc), desc, badge, hex_id=hex_id)

    def _family_member_descs(self, cat_id):
        """Prop/flora exemplar descriptors belonging to family cat_id.

        Single traversal shared by the "is this a family" test and the member
        name/count display in :meth:`_family_item`.
        """
        members = []
        try:
            descriptors = VirtualDat.this.categories[cat_id].descriptors
        except Exception:
            return members
        for desc in descriptors:
            try:
                if desc.exemplar.entry.tgi[0] != 1697917002:
                    continue
                if desc.exemplar.GetProp(16)[0] not in (30, 15):
                    continue
                members.append(desc)
            except Exception:
                pass
        return members

    def _family_item(self, cat_id, member_descs=None):
        hex_id = hex2str(cat_id)[2:]
        label = ''
        try:
            category = VirtualDat.this.categories[cat_id]
            label = category.Name or ''
        except Exception:
            pass
        if not label:
            label = VirtualDat.this.builtin_family_names.get(cat_id, '')
        if not label:
            label = hex_id
        if member_descs is None:
            member_descs = self._family_member_descs(cat_id)
        names = []
        for desc in member_descs:
            try:
                name = desc.exemplar.GetProp(32)
            except Exception:
                continue
            if name:
                names.append(str(name[0]))
        sublabel = '%d %s' % (len(names), LEXAssetBrowserMembers) if names else ''
        return LEAssetItem('family', label, sublabel, FamilyProxy(cat_id), cat_id,
                           LEXAssetBrowserFamilyBadge, ' '.join(names), hex_id=hex_id)

    def _build_items(self):
        items = []
        if self.scope == 'lot':
            for iid in getattr(self.editor, 'lotBaseTextures', []):
                entry = VirtualDat.this.getEntry(2058686020, 159781726, iid)
                if entry is not None:
                    items.append(self._texture_item(entry, False))
            for iid in getattr(self.editor, 'lotOverTextures', []):
                entry = VirtualDat.this.getEntry(2058686020, 159781726, iid)
                if entry is not None:
                    items.append(self._texture_item(entry, True))
            for desc in getattr(self.editor, 'lotPropDescs', []):
                items.append(self._prop_item(desc, False))
            for desc in getattr(self.editor, 'lotEffectDescs', []):
                items.append(self._prop_item(desc, effect=True))
            for desc in getattr(self.editor, 'lotFloraDescs', []):
                items.append(self._prop_item(desc, True))
            for cat_id in getattr(self.editor, 'lotFamiliesPropID', []):
                items.append(self._family_item(cat_id))
            return items
        # Library/favorites: the full plugin asset universe. Building it walks
        # every texture/prop/effect/flora/family descriptor with several
        # GetProp calls each, so the result is cached and reused until the
        # underlying collections change size (see _library_fingerprint).
        fingerprint = self._library_fingerprint()
        if self._library_cache is not None and self._library_cache[0] == fingerprint:
            items = self._library_cache[1]
        else:
            items = self._build_library_items()
            self._library_cache = (fingerprint, items)
        if self.scope == 'favorites':
            if self.active_group and self.active_group in self.groups:
                members = self.groups[self.active_group]
                return [it for it in items if it.fav_key in members]
            return [it for it in items if it.fav_key in self.favorites]
        return list(items)

    @staticmethod
    def _library_fingerprint():
        """Cheap change signal for the library cache.

        Descriptors are only ever appended to categories mid-session (see
        AddDescRecurs), so collection sizes plus the VirtualDat identity are
        enough to detect additions and full plugin reloads.
        """
        vd = VirtualDat.this
        counts = [id(vd),
                  len(getattr(vd, 'baseTexEntries', ())),
                  len(getattr(vd, 'overTexEntries', ()))]
        for cat_id in (210746660, EFFECT_CATEGORY_ID, 1830116951):
            category = vd.categories.get(cat_id)
            counts.append(len(category.descriptors) if category is not None else 0)
        for root_id in (4089086497, 4089087265):
            category = vd.categories.get(root_id)
            if category is None:
                counts.append(0)
                counts.append(0)
                continue
            counts.append(len(category.childs))
            counts.append(sum(len(sub.descriptors) for sub in category.childs))
        return tuple(counts)

    def _build_library_items(self):
        items = []
        for entry in getattr(VirtualDat.this, 'baseTexEntries', []):
            items.append(self._texture_item(entry, False))
        for entry in getattr(VirtualDat.this, 'overTexEntries', []):
            items.append(self._texture_item(entry, True))
        prop_category = VirtualDat.this.categories.get(210746660)
        if prop_category is not None:
            prop_descs = prop_category.descriptors
        else:
            prop_descs = []
        for desc in prop_descs:
            try:
                if desc.exemplar.entry.tgi[0] == 1697917002 and desc.exemplar.GetProp(16)[0] in (30, 15):
                    items.append(self._prop_item(desc, False))
            except Exception:
                pass
        effect_category = VirtualDat.this.categories.get(EFFECT_CATEGORY_ID)
        effect_descs = effect_category.descriptors if effect_category is not None else []
        for desc in effect_descs:
            if IsEffectDesc(desc):
                items.append(self._prop_item(desc, effect=True))
        flora_category = VirtualDat.this.categories.get(1830116951)
        if flora_category is not None:
            flora_descs = flora_category.descriptors
        else:
            flora_descs = []
        for desc in flora_descs:
            try:
                if desc.exemplar.entry.tgi[0] == 1697917002 and desc.exemplar.GetProp(16)[0] in (30, 15):
                    items.append(self._prop_item(desc, True))
            except Exception:
                pass
        for root_id in (4089086497, 4089087265):
            category = VirtualDat.this.categories.get(root_id)
            if category is None:
                continue
            for sub in category.childs:
                member_descs = self._family_member_descs(sub.ID)
                if member_descs:
                    items.append(self._family_item(sub.ID, member_descs))
        return items

    def ApplyFilters(self):
        if self._destroyed:
            return
        text = self.search.GetValue().strip().lower()
        pool = self._items_by_kind.get(self.kind_filter, self.all_items)
        if text:
            filtered = [item for item in pool if text in item.search_text]
        else:
            filtered = pool
        self._filtered_items = filtered
        self.count_label.SetLabel('%d' % len(filtered))
        if self.presentation.GetValue():
            self.list.SetItems(filtered)
        else:
            self.grid.SetItems(filtered)


class LETreeCtrl(wx.TreeCtrl):

    def __init__(self, frame, virtualDAT, parent):
        wx.TreeCtrl.__init__(self, parent, -1)
        self.virtualDAT = virtualDAT
        self.root = self.AddRoot(LETreeTools)
        self.texturesItem = self.AppendItem(self.root, LETreeTextures)
        self.baseTexturesItem = self.AppendItem(self.texturesItem, LETreeBaseTextures)
        self.overlayTexturesItem = self.AppendItem(self.texturesItem, LETreeOverlayTextures)
        self.propsItem = self.AppendItem(self.root, LETreeProps)
        self.singlePropsItemTGI = self.AppendItem(self.propsItem, LETreePropsByTGI)
        self.singlePropsItemName = self.AppendItem(self.propsItem, LETreePropsByName)
        self.effectsItem = self.AppendItem(self.propsItem, LEXAssetBrowserEffects)
        self.familiesPropsItem = self.AppendItem(self.propsItem, LETreePropsFamily)
        self.floraItem = self.AppendItem(self.root, LETreeFlora)
        self.lotItem = self.AppendItem(self.root, LETreeLot)
        self.lotBaseTexturesItem = self.AppendItem(self.lotItem, LETreeBaseTextures)
        self.lotOverlayTexturesItem = self.AppendItem(self.lotItem, LETreeOverlayTextures)
        self.lotPropsItem = self.AppendItem(self.lotItem, LETreeProps)
        self.lotFloraItem = self.AppendItem(self.lotItem, LETreeFlora)
        self.lotIcon = self.AppendItem(self.lotItem, LETreeIcon)
        self.personalItem = self.AppendItem(self.root, LETreePref)
        self.personalBaseTexturesItem = self.AppendItem(self.personalItem, LETreeBaseTextures)
        self.personalOverlayTexturesItem = self.AppendItem(self.personalItem, LETreeOverlayTextures)
        self.personalPropsItem = self.AppendItem(self.personalItem, LETreeProps)
        self.personalFloraItem = self.AppendItem(self.personalItem, LETreeFlora)

        def IsItAPropFamilies(entries):
            for desc in entries:
                if desc.exemplar.entry.tgi[0] != 1697917002:
                    continue
                if desc.exemplar.GetProp(16)[0] != 30 and desc.exemplar.GetProp(16)[0] != 15:
                    continue
                return True

            return False

        listSub = self.virtualDAT.categories[4089086497].childs[:]
        listSub.sort(key=lambda n: n.ID)
        for sub in listSub:
            if IsItAPropFamilies(sub.descriptors):
                idx = self.AppendItem(self.familiesPropsItem, sub.Name)
                self.SetPyData(idx, sub.ID)

        listSub = self.virtualDAT.categories[4089087265].childs[:]
        listSub.sort(key=lambda n: n.ID)
        for sub in listSub:
            if IsItAPropFamilies(sub.descriptors):
                idx = self.AppendItem(self.familiesPropsItem, sub.Name)
                self.SetPyData(idx, sub.ID)

        self.Bind(wx.EVT_MENU, frame.OnDeleteKey, id=wx.ID_CUT)
        self.SetAcceleratorTable(wx.AcceleratorTable([(wx.ACCEL_NORMAL, wx.WXK_DELETE, wx.ID_CUT)]))
        self.lotSizeXOver = frame.lotSizeXOver
        self.lotSizeYOver = frame.lotSizeXOver

    def IsUnder(self, root, item):
        if item == self.root:
            return False
        if item == root:
            return True
        return self.IsUnder(root, self.GetItemParent(item))


class TextureDlg(wx.Frame):

    def __init__(self, parent, style=wx.CLIP_CHILDREN | wx.MAXIMIZE_BOX | wx.MINIMIZE_BOX | wx.CAPTION | wx.FRAME_TOOL_WINDOW | wx.FRAME_FLOAT_ON_PARENT | wx.RESIZE_BORDER):
        wx.Frame.__init__(self, parent, -1, title=LEMainTitle, style=style)
        self.Bind(wx.EVT_CLOSE, self.OnCloseWindow)
        self.parent = parent
        self.lotSizeXOver = parent.lotSizeXOver
        self.lotSizeYOver = parent.lotSizeXOver
        self.currentItem = None
        self.SetMinSize((300, 300))
        splitter = wx.SplitterWindow(self, -1, style=wx.CLIP_CHILDREN | wx.SP_LIVE_UPDATE | wx.SP_3D)
        leftPanel = wx.Panel(splitter)
        self.tree = LETreeCtrl(self, VirtualDat.this, leftPanel)
        self.tree.ExpandAll()
        leftBox = wx.BoxSizer(wx.VERTICAL)
        leftBox.Add(self.tree, 1, wx.EXPAND)
        self.bConfig = wx.Button(leftPanel, -1, LEToggleTop, (-1, -1))
        pin_icon = 'pinned' if self.GetWindowStyleFlag() & wx.FRAME_FLOAT_ON_PARENT else 'pin'
        set_button_icon(self.bConfig, pin_icon)
        self.bConfig.Bind(wx.EVT_BUTTON, self.OnButton)
        leftBox.Add(self.bConfig, 0, wx.EXPAND)
        leftPanel.SetSizer(leftBox)
        leftPanel.Layout()
        self.tree.ExpandAll()
        self.Bind(wx.EVT_TREE_SEL_CHANGED, self.OnSelChanged, self.tree)
        self.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self.OnRightUp, self.tree)
        self.propList = ImageListCtrl(self, splitter, VirtualDat.this.ilBase, None, FillListForNothing, DisplayNameForTex)
        splitter.SplitVertically(leftPanel, self.propList, 120)
        splitter.SetMinimumPaneSize(120)
        self.parent.lotFamiliesPropID.sort()
        for familyID in self.parent.lotFamiliesPropID:
            self.CreateSubFamilies(familyID, self.tree.lotPropsItem)

        self.groups = []
        groups_file = user_data_path('groups.ini')
        if groups_file.exists():
            with open(groups_file, 'r', encoding='utf-8', errors='replace') as group_file:
                exec(compile(group_file.read(), 'groups.ini', 'exec'), globals(), locals())
        dt = TreeDropTarget(self.tree)
        self.tree.SetDropTarget(dt)
        return

    def OnButton(self, event):
        style = 0
        if self.GetWindowStyleFlag() & wx.FRAME_FLOAT_ON_PARENT != wx.FRAME_FLOAT_ON_PARENT:
            self.SetWindowStyle(self.GetWindowStyleFlag() | wx.FRAME_FLOAT_ON_PARENT)
            style = wx.CLIP_CHILDREN | wx.MAXIMIZE_BOX | wx.MINIMIZE_BOX | wx.CAPTION | wx.FRAME_TOOL_WINDOW | wx.FRAME_FLOAT_ON_PARENT | wx.RESIZE_BORDER
        else:
            self.SetWindowStyle(self.GetWindowStyleFlag() - wx.FRAME_FLOAT_ON_PARENT)
            style = wx.CLIP_CHILDREN | wx.MAXIMIZE_BOX | wx.MINIMIZE_BOX | wx.CAPTION | wx.FRAME_TOOL_WINDOW | wx.RESIZE_BORDER
        self.parent.LETools = None
        self.Save()
        dlg = TextureDlg(self.parent, style)
        dlg.Show()
        self.Close()
        self.parent.LETools = dlg
        return

    def ReBuildLot(self):
        self.parent.lotFamiliesPropID.sort()
        self.tree.DeleteChildren(self.tree.lotPropsItem)
        for familyID in self.parent.lotFamiliesPropID:
            self.CreateSubFamilies(familyID, self.tree.lotPropsItem)

        if self.currentItem is not None:
            if self.tree.IsUnder(self.tree.lotItem, self.currentItem):
                self.Redraw(self.currentItem, self.tree)
        return

    def OnDrop(self, data, item):
        pass

    def OnDropFile(self, filenames, item):
        pass

    def IsItPersonalGroup(self, item):
        lst = [
         self.tree.personalBaseTexturesItem, self.tree.personalOverlayTexturesItem, self.tree.personalPropsItem, self.tree.personalFloraItem]
        for treeItem in lst:
            if self.tree.IsUnder(treeItem, item):
                data = self.tree.GetPyData(item)
                if data and data.__class__ == GroupProxy:
                    return data

        return None

    def OnDeleteKey(self, event):
        item = self.currentItem
        if self.IsItPersonalGroup(item) is not None:
            dlg = wx.MessageDialog(self, LEConfirmDeletGroupMsg, LEConfirmDeletGroupTitle, wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION)
            if dlg.ShowModal() == wx.ID_YES:
                self.OnDeleteGroup(event)
            dlg.Destroy()
        else:
            lst = [
             self.tree.personalBaseTexturesItem, self.tree.personalOverlayTexturesItem, self.tree.personalPropsItem, self.tree.personalFloraItem]
            for treeItem in lst:
                if self.tree.IsUnder(treeItem, item):
                    data = self.tree.GetPyData(item)
                    if data and data.__class__ != GroupProxy:
                        dlg = wx.MessageDialog(self, LEConfirmDeletFamilyMsg, LEConfirmDeletFamilyTitle, wx.YES_NO | wx.YES_DEFAULT | wx.ICON_INFORMATION)
                        if dlg.ShowModal() == wx.ID_YES:
                            self.OnRemoveFamily(event)
                        dlg.Destroy()
                        break

        return

    def OnRightUp(self, event):
        item = event.GetItem()
        if item:
            self.currentItem = item
            self.tree.SelectItem(item)
            lst = [self.tree.personalBaseTexturesItem, self.tree.personalOverlayTexturesItem, self.tree.personalPropsItem, self.tree.personalFloraItem]
            for treeItem in lst:
                if self.tree.IsUnder(treeItem, item):
                    menu = wx.Menu()
                    id = -1
                    if item == treeItem:
                        id = menu.Append(-1, LEMenuCreateGroup)
                        self.Bind(wx.EVT_MENU, self.OnAddGroup, id)
                    else:
                        data = self.tree.GetPyData(item)
                        if data and data.__class__ == GroupProxy:
                            id = menu.Append(-1, LEMenuDeleteGroup)
                            self.Bind(wx.EVT_MENU, self.OnDeleteGroup, id)
                        elif data:
                            catID = data
                            id = menu.Append(-1, LEMenuDeleteFamily)
                            self.Bind(wx.EVT_MENU, self.OnRemoveFamily, id)
                        if id != -1:
                            self.PopupMenu(menu)
                    menu.Destroy()
                    break

    def AddGroup(self, group):
        self.groups.append(group)
        group.AddToTree(self.tree)

    def OnAddGroup(self, event):
        dlg = wx.TextEntryDialog(self, LEGroupNameDlg, LEGroupNameDlgTitle, '')
        if dlg.ShowModal() == wx.ID_OK:
            name = dlg.GetValue()
            kind = 0
            if self.currentItem == self.tree.personalBaseTexturesItem:
                kind = 0
            elif self.currentItem == self.tree.personalOverlayTexturesItem:
                kind = 1
            elif self.currentItem == self.tree.personalPropsItem:
                kind = 2
            elif self.currentItem == self.tree.personalFloraItem:
                kind = 4
            group = GroupProxy(name, kind)
            self.AddGroup(group)
            self.tree.Expand(self.currentItem)
            self.Refresh(False)
        dlg.Destroy()

    def OnRemoveFamily(self, event):
        catID = self.tree.GetPyData(self.currentItem)
        self.tree.DeleteChildren(self.currentItem)
        self.tree.Delete(self.currentItem)
        parentItem = self.tree.GetItemParent(self.currentItem)
        self.currentItem = parentItem
        group = self.tree.GetPyData(self.currentItem)
        group.RemoveItem(catID)
        self.Refresh(False)

    def OnDeleteGroup(self, event):
        group = self.tree.GetPyData(self.currentItem)
        self.groups.remove(group)
        self.tree.DeleteChildren(self.currentItem)
        self.tree.Delete(self.currentItem)
        self.Refresh(False)
        self.currentItem = None
        return

    def CreateSubFamilies(self, familyID, rootItem):
        sub = VirtualDat.this.categories[familyID]
        idx = self.tree.AppendItem(rootItem, sub.Name)
        self.tree.SetPyData(idx, sub.ID)

    def OnSelChanged(self, event):
        item = event.GetItem()
        self.currentItem = item
        tree = event.GetEventObject()
        self.Redraw(self.currentItem, tree)

    def Redraw(self, item, tree):
        if item == tree.baseTexturesItem:
            self.propList.Reset(VirtualDat.this.ilBase, VirtualDat.this.baseTexEntries, FillListForTex, DisplayNameForTex)
        elif item == tree.overlayTexturesItem:
            self.propList.Reset(VirtualDat.this.ilOver, VirtualDat.this.overTexEntries, FillListForTex, DisplayNameForTex)
        elif item == tree.singlePropsItemTGI:
            VirtualDat.this.categories[210746660].descriptors.sort(key=lambda n: n.exemplar.entry.tgi)
            self.propList.Reset(VirtualDat.this.ilStandardModels, VirtualDat.this.categories[210746660].descriptors, FillListForProps, DisplayNameForPropsTGI)
        elif item == tree.singlePropsItemName:
            VirtualDat.this.categories[210746660].descriptors.sort(key=lambda n: n.name.upper())
            self.propList.Reset(VirtualDat.this.ilStandardModels, VirtualDat.this.categories[210746660].descriptors, FillListForProps, DisplayNameForPropsName)
        elif item == tree.effectsItem:
            VirtualDat.this.categories[EFFECT_CATEGORY_ID].descriptors.sort(key=lambda n: n.name.upper())
            self.propList.Reset(VirtualDat.this.ilStandardModels, VirtualDat.this.categories[EFFECT_CATEGORY_ID].descriptors, FillListForProps, DisplayNameForPropsName)
        elif item == tree.floraItem:
            VirtualDat.this.categories[1830116951].descriptors.sort(key=lambda n: n.name.upper())
            self.propList.Reset(VirtualDat.this.ilStandardModels, VirtualDat.this.categories[1830116951].descriptors, FillListForProps, DisplayNameForPropsName)
        elif item == tree.lotBaseTexturesItem:
            lst = [ VirtualDat.this.getEntry(2058686020, 159781726, IID) for IID in self.parent.lotBaseTextures ]
            lst.sort(key=lambda n: n.tgi)
            self.propList.Reset(VirtualDat.this.ilBase, lst, FillListForTex, DisplayNameForTex)
        elif item == tree.lotOverlayTexturesItem:
            lst = [ VirtualDat.this.getEntry(2058686020, 159781726, IID) for IID in self.parent.lotOverTextures ]
            lst.sort(key=lambda n: n.tgi)
            self.propList.Reset(VirtualDat.this.ilOver, lst, FillListForTex, DisplayNameForTex)
        elif item == tree.lotPropsItem:
            self.parent.lotPropDescs.sort(key=lambda n: n.name.upper())
            self.propList.Reset(VirtualDat.this.ilStandardModels, self.parent.lotPropDescs, FillListForPropsAsSingle, DisplayNameForPropsName)
        elif item == tree.lotFloraItem:
            self.parent.lotFloraDescs.sort(key=lambda n: n.name.upper())
            self.propList.Reset(VirtualDat.this.ilStandardModels, self.parent.lotFloraDescs, FillListForPropsAsSingle, DisplayNameForPropsName)
        elif item == tree.lotIcon:
            IID = self.parent.exemplar.entry.tgi[2]
            entry = VirtualDat.this.getEntry(2238569388, 1782082854, IID)
            self.propList.Reset(VirtualDat.this.ilIcon, [entry], FillListForIcon, DisplayNameForIcon)
        else:
            catID = tree.GetPyData(item)
            if catID is not None:
                if catID.__class__ == GroupProxy:
                    catID.Display(self.propList)
                else:
                    VirtualDat.this.categories[catID].descriptors.sort(key=lambda n: n.name.upper())
                    self.propList.Reset(VirtualDat.this.ilStandardModels, VirtualDat.this.categories[catID].descriptors, FillListForPropsAsFamily, DisplayNameForPropsName, catID)
            else:
                self.propList.Reset(VirtualDat.this.ilBase, None, FillListForNothing, DisplayNameForTex)
        return

    def Save(self):
        fout = open(ensure_user_data_dir() / 'groups.ini', 'wt')
        x, y = self.GetPosition()
        w, h = self.GetSize()
        fout.write('self.Move( ( %d, %d ) )\n' % (x, y))
        fout.write('self.SetSize( ( %d, %d ) )\n' % (w, h))
        for group in self.groups:
            group.Save(fout)

        fout.close()

    def OnCloseWindow(self, event):
        self.Save()
        self.parent.LETools = None
        event.Skip()
        return True

