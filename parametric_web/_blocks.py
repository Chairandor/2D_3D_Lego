"""Grid, openings, facades and roofs from the architectural collection builder."""
import math
import zlib

import numpy as np

from ._parts import Parts, yaw
from .schema import window_elevation


class Building:
    def __init__(self, specification: dict):
        self.spec = specification
        self.kit = Parts()
        self.parts = self.kit.parts
        self.w, self.d = specification['size']
        self.offset = 12
        self.grid = np.full((self.w+24, self.d+24, 512), -1, dtype=np.int16)
        self.plate_only = np.zeros(self.grid.shape, dtype=bool)
        self.volumes = []
        self.openings = []

    def put(self, x, y, w, d, bottom, top, color, force_plates=False):
        assert all(int(v) == v for v in (x, y, w, d, bottom, top))
        x, y, w, d, bottom, top = map(int, (x, y, w, d, bottom, top))
        if w <= 0 or d <= 0 or top <= bottom:
            return
        assert x >= -12 and y >= -12 and x+w <= self.w+12 and y+d <= self.d+12 and 0 <= bottom < top < 512
        self.grid[x+12:x+w+12, y+12:y+d+12, bottom:top] = color
        if color>=0 and (top-bottom<=2 or force_plates):
            self.plate_only[x+12:x+w+12,y+12:y+d+12,bottom:top]=True

    def add(self, part, color, x, y, top, module, angle=0, matrix=None):
        self.kit.add(part, color, x, y, top, module, angle, matrix)

    def exposed(self, x, y, z, block):
        return not any(other is not block and other['x'] <= x < other['x']+other['w']
                       and other['y'] <= y < other['y']+other['d'] and other['bottom'] <= z < other['top']
                       for other in self.volumes)

    def block(self, block):
        x, y, w, d = block['rect']
        heights = block.get('heights', [block.get('pitch', 24)]*block.get('floors', 1))
        bottom = block.get('bottom', 6)
        top = bottom+sum(heights)
        b = {**block, 'x': x, 'y': y, 'w': w, 'd': d, 'heights': heights, 'bottom': bottom, 'top': top}
        self.volumes.append(b)
        wall, band = b.get('wall', 503), b.get('band', 15)
        current = bottom
        for floor, height in enumerate(heights):
            self.put(x, y, w, d, current, current+2, b.get('floor_color', 71))
            color = b.get('ground_wall', wall) if floor == 0 else wall
            for wx, wy, ww, dd in ((x,y,w,1),(x,y+d-1,w,1),(x,y,1,d),(x+w-1,y,1,d)):
                self.put(wx, wy, ww, dd, current+2, current+height, color)
                self.put(wx, wy, ww, dd, current+height-b.get('band_height',2), current+height, band)
                if floor == 0 and b.get('wainscot'):
                    self.put(wx, wy, ww, dd, current+2, current+min(9,height-3), b['wainscot'])
            current += height
        self.put(x, y, w, d, top, top+2, band)
        return b

    def window(self, b, face, start, width, bottom, height, style='classic'):
        x, y, w, d = b['x'], b['y'], b['w'], b['d']
        if face == 'front':
            rx, ry, rw, rd = x+start, y, width, 1
            outside = (rx+width/2, y-.5)
            angle = 0
        elif face == 'back':
            rx, ry, rw, rd = x+start, y+d-1, width, 1
            outside = (rx+width/2, y+d+.5)
            angle = 180
        elif face == 'right':
            rx, ry, rw, rd = x+w-1, y+start, 1, width
            outside = (x+w+.5, ry+width/2)
            angle = -90
        else:
            rx, ry, rw, rd = x, y+start, 1, width
            outside = (x-.5, ry+width/2)
            angle = 90
        if not self.exposed(*outside, bottom+height/2, b):
            return
        self.openings.append((rx,ry,rw,rd,bottom,bottom+height))
        frame = b.get('frame', 15)
        if style == 'louver':
            for h in range(bottom, bottom+height, 3):
                for delta in range(0, width, 2):
                    cx, cy = ((rx+delta+1,ry+.5) if face in ('front','back') else (rx+.5,ry+delta+1))
                    self.add('2877', b.get('louver_color', 72), cx, cy, h+3, 'mechanical_louvers', angle)
            return
        if style == 'glass':
            # Curtain walls use transparent structural bricks between the facade's
            # explicit piers and floor bands, not small punched-window frames.
            for h in range(bottom,bottom+height,3):
                for delta in range(0,width,2):
                    cx,cy=((rx+delta+1,ry+.5) if face in ('front','back') else (rx+.5,ry+delta+1))
                    self.add('3004',b.get('glass',43),cx,cy,h+3,f'{face}_curtain_glazing',angle)
            return
        for h in range(bottom, bottom+height, 9):
            for delta in range(0, width, 4):
                cx, cy = ((rx+delta+2,ry+.5) if face in ('front','back') else (rx+.5,ry+delta+2))
                modern = style == 'glass'
                self.add('60594' if modern else '3853', frame, cx, cy, h+9, f'{face}_window_frames', angle)
                if modern:
                    self.add('86210', b.get('glass',43), cx, cy, h+9, f'{face}_glazing', angle)
                else:
                    shift = yaw(angle)@np.array([0.,0.,-.2])
                    self.add('3855b', b.get('glass',43), cx+shift[0], cy+shift[2], h+4.5,
                             f'{face}_glazing', angle)
                if b.get('shutters') and face == 'front':
                    if delta == 0:
                        self.add('3856', b.get('shutter_color',0), rx-.2, ry-.2, h+9, 'shutters',90)
                    if delta+4 == width:
                        self.add('3856', b.get('shutter_color',0), rx+width+.2, ry-.2, h+9,'shutters',-90)

    def door(self, b, start, bottom=None, face='front', bay_width=None, bay_height=24, dock=False):
        bottom = b['bottom']+2 if bottom is None else bottom
        if face == 'front':
            x,y,angle=b['x']+start,b['y'],0
            outside=(x+2,y-.5)
        elif face == 'right':
            x,y,angle=b['x']+b['w']-1,b['y']+start,-90
            outside=(x+1.5,y+2)
        else:
            raise ValueError(face)
        if not self.exposed(*outside,bottom+9,b):
            return
        width = bay_width or 4
        height = bay_height if bay_width else 18
        rw,rd=(width,1) if face=='front' else (1,width)
        self.openings.append((x,y,rw,rd,bottom,bottom+height))
        if bay_width:
            for z in range(bottom,bottom+height,3):
                for delta in range(0,width,2):
                    cx,cy=(x+delta+1,y+.5) if face=='front' else (x+.5,y+delta+1)
                    glazing=b.get('bay_glass_band') and z-bottom==12
                    self.add('3004' if glazing else '2877',43 if glazing else b.get('bay_color',15),
                             cx,cy,z+3,'loading_door',angle)
            if dock and face=='front':
                # Exposed rubber bumpers and a supported loading lip.
                self.put(x-1,y-1,1,1,b['bottom'],bottom+height,0)
                self.put(x+width,y-1,1,1,b['bottom'],bottom+height,0)
                self.put(x-1,y-1,width+2,1,bottom+height,bottom+height+2,0)
                self.put(x,y-2,width,2,1,bottom,71)
        else:
            cx,cy=(x+2,y+.5) if face=='front' else (x+.5,y+2)
            self.add('60596',b.get('door_frame',15),cx,cy,bottom+18,'entry_frame',angle)
            shift=yaw(angle)@np.array([-1.6,0.,-.15])
            self.add('60623',b.get('door_color',0),cx+shift[0],cy+shift[2],bottom+18,'entry_leaf',angle)

    def facades(self,b):
        z=b['bottom']
        style=b.get('style','classic')
        for floor,H in enumerate(b['heights']):
            sill, wh = window_elevation(b, H)
            low = z + sill
            widths = b.get('window_width', 4)
            front=b.get('front',None)
            side=b.get('side',None)
            if front is None:
                gap=b.get('window_gap',4)
                front=list(range(gap,b['w']-widths,gap+widths))
            if side is None:
                side=list(range(4,b['d']-widths,4+widths))
            for face,positions in [('front',front),('right',side),('back',b.get('back',front)),
                                    ('left',b.get('left',side))]:
                for item in positions:
                    start,width=(item,widths) if isinstance(item,int) else item
                    limit=b['w'] if face in ('front','back') else b['d']
                    if not (1<=start and start+width<=limit-1):
                        continue
                    # Entry and bay reservations have precedence on their floor.
                    if face=='front':
                        entry_height = 29 if b.get('entry_transom') else 20
                        blocked=[(v,4) for v in b.get('doors',[]) if floor==b.get('entry_floor',0) and low < z+entry_height]
                        if floor==0:
                            blocked += [(v[0],v[1]) for v in b.get('bays',[]) if low < b['bottom']+3+v[2]]
                        padding=0 if style=='glass' else 1
                        if any(start<a+width2+padding and start+width>a-padding for a,width2 in blocked):
                            continue
                    if face=='right' and floor==0:
                        if any(start<v[0]+v[1] and start+width>v[0] and low<b['bottom']+3+v[2]
                               for v in b.get('side_bays',[])):
                            continue
                    self.window(b,face,start,width,low,wh,style)
            z+=H
        for start in b.get('doors',[]):
            bottom = b['bottom'] + sum(b['heights'][:b.get('entry_floor',0)]) + 2
            self.door(b, start, bottom=bottom)
            if b.get('entry_transom'):
                self.window(b, 'front', start, 4, bottom + 18, 9)
        for bay in b.get('bays',[]):
            start,width,height=bay[:3]
            self.door(b,start,bottom=b['bottom']+3, bay_width=width,bay_height=height,
                      dock=b.get('docks',False))
        for bay in b.get('side_bays',[]):
            self.door(b,bay[0],face='right',bottom=b['bottom']+3,bay_width=bay[1],bay_height=bay[2])
        if b.get('fins'):
            for start in b['fins']:
                self.put(b['x']+start,b['y']-1,1,1,b['bottom'],b['top']+2,b.get('fin_color',15))

    def roof(self,b):
        roof=b.get('roof','flat')
        if roof=='none':
            return
        x,y,w,d,base=b['x'],b['y'],b['w'],b['d'],b['top']+3
        color=b.get('roof_color',72)
        if roof=='flat':
            self.put(x,y,w,d,b['top'],base,color,force_plates=True)
            if b.get('parapet',True):
                for xx,yy,ww,dd in ((x,y,w,1),(x,y+d-1,w,1),(x,y,1,d),(x+w-1,y,1,d)):
                    self.put(xx,yy,ww,dd,base,base+2,b.get('cap',color))
            return
        if roof=='arch':
            self.put(x,y,w,d,b['top'],base,15,force_plates=True)
            for u in range(0,w,2):
                # A shallow arched profile, discretised using genuine tiles/plates.
                t=(u+1-w/2)/(w/2)
                rise=round(b.get('arch_rise',12)*math.sqrt(max(0.,1-t*t)))
                self.put(x+u,y,min(2,w-u),d,base,base+rise,503)
                self.put(x+u,y,min(2,w-u),d,base+rise,base+rise+1,color)
            return
        if roof=='sawtooth':
            segment=8
            self.put(x,y,w,d,b['top'],base,15,force_plates=True)
            for sy in range(y,y+d,segment+1):
                depth=min(segment,y+d-sy)
                for row in range(depth//2):
                    if row:
                        self.put(x,sy+2*row,w,depth-2*row,base,base+3*row,503)
                    for vx in range(x+1,x+w,2):
                        self.add('3298',color,vx,sy+1.5+2*row,base+3*(row+1),'sawtooth_roof')
                # Roof clerestory glazing is represented by blue vertical masonry.
                self.put(x,sy+depth-1,w,1,base,base+3*(depth//2-1),b.get('glass_color',36))
            return
        axis=b.get('roof_axis','y')
        step, number = {'gable18': (3, '30363'), 'gable': (2, '3298'),
                        'gable45': (1, '3039')}[roof]
        B,V=(w,d) if axis=='x' else (d,w)
        assert B%(2*step)==0,(b['rect'],roof)
        rows=B//(2*step)
        # Deck extends one stud on the pitched sides; rakes stay inside the block span.
        if axis=='x':
            self.put(x-1,y,w+2,d,b['top'],base,b.get('trim',15),force_plates=True)
        else:
            self.put(x,y-1,w,d+2,b['top'],base,b.get('trim',15),force_plates=True)
        for level in range(rows-1):
            lo,hi=step*(level+1),B-step*(level+1)
            if axis=='x':
                self.put(x+lo,y,hi-lo,d,base+3*level,base+3*(level+1),b.get('gable_color',b.get('wall',503)))
            else:
                self.put(x,y+lo,w,hi-lo,base+3*level,base+3*(level+1),b.get('gable_color',b.get('wall',503)))
        for row in range(rows):
            origins=(step-.5+step*row,B-step+.5-step*row)
            for v in range(1,V,2):
                for side,u in enumerate(origins):
                    xx,yy=(x+u,y+v) if axis=='x' else (x+v,y+u)
                    angle=(90 if side==0 else -90) if axis=='x' else (0 if side==0 else 180)
                    rake = roof == 'gable45' and v in (1, V-1)
                    slope_color = b.get('trim', color) if rake else color
                    self.add(number,slope_color,xx,yy,base+3*(row+1),'pitched_roof',angle)
        # Ridge tiles/plates clip to the highest slope studs.
        if axis=='x':
            self.put(x+B//2-1,y,2,d,base+3*rows,base+3*rows+1,color)
        else:
            self.put(x,y+B//2-1,w,2,base+3*rows,base+3*rows+1,color)
        if b.get('gable_window_width'):
            width = b['gable_window_width']
            # Centre the nine-plate frame vertically within the triangle that
            # can support its full width, leaving room for the roof slopes.
            spare_rows = (B - width) // (2 * step) - 4
            sill = base + 1 + 3 * (spare_rows // 2)
            start = (B - width) // 2
            self.window(b, 'front' if axis == 'x' else 'right', start, width, sill, 9)
            if axis == 'x':
                reveal = min(d - 2, 3)
                self.openings.append((x + start, y + 1, width, reveal, sill, sill + 9))
            else:
                reveal = min(w - 2, 3)
                self.openings.append((x + w - 1 - reveal, y + start, reveal, width, sill, sill + 9))

    def extras(self):
        for item in self.spec.get('features',[]):
            kind=item['kind']
            x,y,w,d=item['rect']
            bottom=item.get('bottom',6)
            if kind=='canopy':
                top=item.get('top',30)
                for xx in (x,x+w-1):
                    for yy in (y,y+d-1):
                        self.put(xx,yy,1,1,bottom,top-2,item.get('column',15))
                self.put(x,y,w,d,top-2,top,item.get('color',72))
            elif kind == 'shed_roof':
                top = item['top']
                trim = item.get('column', 308)
                self.put(x, y, w, d, top - 2, top, trim, force_plates=True)
                for row in range(d // 3):
                    if row:
                        self.put(x, y + 3 * row, w, d - 3 * row,
                                 top + 3 * (row - 1), top + 3 * row, trim)
                    for xx in range(x + 1, x + w, 2):
                        self.add('30363', item.get('color', 72), xx, y + 3 * row + 2.5,
                                 top + 3 * (row + 1), 'shed_roof')
            elif kind=='balconies':
                for z in item['levels']:
                    self.put(x,y,w,d,z,z+2,item.get('color',15))
                    for xx in range(x+2,x+w-1,4):
                        self.add('3185',item.get('rail',71),xx,y+.5,z+8,'balcony_railing')
            elif kind=='steps':
                for k in range(item.get('count',4)):
                    self.put(x,y+k,w,max(1,d-k),1,bottom+2*k,item.get('color',71))
            elif kind=='stairs':
                H=item.get('pitch',24)
                for floor in range(item.get('floors',2)):
                    z=bottom+H*floor
                    self.put(x-1,y,w+2,d,z,z+1,71)
                    run=H//2
                    for k in range(run):
                        self.put(x,y+k,w,1,z+1,z+2*(k+1),71)
                    self.put(x-4,y+run-1,w+8,max(1,d-run+1),z+H,z+H+2,71)
            elif kind=='chimney':
                self.put(x,y,w,d,bottom,item['top'],item.get('color',484))
                self.put(x-1,y-1,w+2,d+2,item['top'],item['top']+1,72)
            elif kind=='utility':
                self.put(x,y,w,d,bottom,item['top'],item.get('color',71))
                self.put(x,y,w,d,item['top'],item['top']+1,72)
            elif kind=='columns':
                for xx in range(x,x+w,item.get('spacing',6)):
                    self.put(xx,y,item.get('width',1),d,bottom,item['top'],item.get('color',15))
            elif kind=='box':
                self.put(x,y,w,d,bottom,item['top'],item.get('color',71))

    def pack(self):
        extent=np.flatnonzero(np.any(self.grid>=0,axis=(0,1)))
        top=int(extent[-1])+1
        for z in range(top):
            current=self.grid[:,:,z]
            if not np.any(current>=0):
                continue
            if z+3<=top:
                eligible=(current>=0)&(self.grid[:,:,z+1]==current)&(self.grid[:,:,z+2]==current)
                eligible &= ~np.any(self.plate_only[:,:,z:z+3],axis=2)
                if np.any(eligible):
                    colors=np.where(eligible,current,-1)
                    masonry=np.isin(colors,self.spec.get('masonry_colors',[484,70,320]))
                    if np.any(masonry):
                        self.kit.cover(np.where(masonry,colors,-1),z,3,'masonry',
                                  catalog=[(2,1,'98283'),(1,1,'3005')],xoff=-12,yoff=-12)
                    self.kit.cover(np.where(masonry,-1,colors),z,3,'structure',xoff=-12,yoff=-12)
                    for k in range(3):
                        self.grid[:,:,z+k][eligible]=-1
            if np.any(current>=0):
                self.kit.cover(current,z,1,'plates',xoff=-12,yoff=-12)
                current[:]=-1

    def run(self):
        # A low display plinth supports projecting facade details as well as walls.
        front=self.spec.get('base_front',5)
        self.put(-3,-front,self.w+6,self.d+front+3,0,1,71)
        self.put(-3,-front,self.w+6,self.d+front+3,1,4,71)
        self.put(-3,-front,self.w+6,self.d+front+3,4,6,71)
        for block in self.spec['blocks']:
            self.block(block)
        for b in self.volumes:
            self.facades(b)
        for b in self.volumes:
            self.roof(b)
        self.extras()
        for x,y,w,d,bottom,top in self.openings:
            self.put(x,y,w,d,bottom,top,-1)
        self.pack()
        accents = self.spec.get('masonry_accents', [])
        if accents:
            for part in self.parts:
                if part['module'] == 'masonry' and part['part'] == '98283':
                    # Spatial hashing gives the stonework a repeatable mix.
                    key = ','.join(str(int(v)) for v in part['position'])
                    bucket = zlib.crc32(key.encode('ascii')) % 101
                    if bucket < 24:
                        part['color'] = accents[bucket % len(accents)]
        return self.parts
