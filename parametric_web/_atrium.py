"""Symmetric inclined louver facade from the frontal SCUT reconstruction."""
import numpy as np

from ._parts import Parts

# Architectural (right, depth, up) to LDraw (right, down, depth).
AXES = np.array([[1., 0., 0.], [0., 0., -1.], [0., 1., 0.]])


class Atrium(Parts):
    def __init__(self, spec):
        super().__init__()
        self.spec = spec
        self.fin = spec.get("fin_color", 134)
        self.frame = spec.get("frame_color", 71)
        self.glass = spec.get("glass_color", 43)
        self.roof = spec.get("roof_color", 72)

    def box(self, x, y, width, depth, z, height, color, module):
        mask = np.full((int(width), int(depth)), color, dtype=np.int16)
        self.cover(mask, z, height, module, xoff=int(x), yoff=int(y))

    def transform(self, start, origin, basis, offset):
        rotation = AXES @ basis @ AXES.T
        for part in self.parts[start:]:
            local = AXES.T @ np.asarray(part["position"]) / 20 - offset
            part["position"] = (20 * AXES @ (origin + basis @ local)).tolist()
            part["matrix"] = (rotation @ np.reshape(part["matrix"], (3, 3))).ravel().tolist()

    @staticmethod
    def courses(height_plates):
        z = 0
        while z < height_plates:
            height = 3 if height_plates - z >= 3 else 1
            yield z, height
            z += height

    def beam(self, start, end, width, depth, color, module):
        start, end = np.array(start, dtype=float), np.array(end, dtype=float)
        length = np.linalg.norm(end - start)
        up = (end - start) / length
        inward = np.array([0., 1., 0.])
        inward -= up * np.dot(inward, up)
        inward /= np.linalg.norm(inward)
        basis = np.column_stack([np.cross(inward, up), inward, up])
        first = len(self.parts)
        for z, h in self.courses(round(length / .4)):
            self.box(0, 0, width, depth, z, h, color, module)
        self.transform(first, start, basis, np.array([width/2, depth/2, 0.]))

    def wing(self, start, end, bottom_width, top_width, module):
        start, end = np.array(start, dtype=float), np.array(end, dtype=float)
        right = np.array([1., 0., 0.])
        slope = end - start
        horizontal_shift = slope[0]
        slope -= right * horizontal_shift
        length = np.linalg.norm(slope)
        up = slope / length
        inward = np.cross(up, right)
        basis = np.column_stack([right, inward, up])
        height_plates = round(length/.4)
        for z, h in self.courses(height_plates):
            fraction = (z+h/2) / height_plates
            width = round(bottom_width + fraction * (top_width-bottom_width))
            first = len(self.parts)
            color = self.roof if z % 18 == 0 else self.glass
            self.box(0, 0, width, 1, z, h, color, module+" glazing")
            self.transform(first, start+right*horizontal_shift*fraction, basis, np.array([0., .5, 0.]))
        for fraction in np.linspace(0, 1, self.spec["ribs_per_wing"]):
            self.beam(start+right*bottom_width*fraction-inward*1.5,
                      end+right*top_width*fraction-inward*1.5,
                      1, 2, self.fin, module+" inclined fins")

    def run(self):
        s = self.spec
        width, depth = s["width"], s["depth"]
        middle = width//2
        bottom, roof = s["wing_bottom_z"], s["roof_z"]
        body_base, roof_level = round(bottom*2.5), round(roof*2.5)
        inset = s["bottom_outer_inset"]
        upper_gap, lower_gap = s["top_atrium_halfwidth"], s["bottom_atrium_halfwidth"]
        for z in range(3):
            self.box(-4, -7, width+8, depth+14, z, 1, self.frame, "display plinth")
        for offset, h in self.courses(body_base-3):
            mask = np.full((width-2*inset, 1), self.glass, dtype=np.int16)
            mask[::8] = self.roof
            mask[middle-inset] = 0
            self.cover(mask, offset+3, h, "ground entry glazing", xoff=inset, yoff=3)
            self.box(inset, depth-1, width-2*inset, 1, offset+3, h, self.glass, "rear plinth")
        bottom_width = middle-lower_gap-inset
        top_width = middle-upper_gap
        self.wing([inset,3,bottom], [0,-2,roof], bottom_width, top_width, "left wing")
        self.wing([middle+lower_gap,3,bottom], [middle+upper_gap,-2,roof],
                  bottom_width, top_width, "right wing")
        self.beam([middle-lower_gap+.5,3,bottom], [middle-upper_gap+.5,-2,roof],
                  1, 3, self.frame, "left entrance reveal")
        self.beam([middle+lower_gap-.5,3,bottom], [middle+upper_gap-.5,-2,roof],
                  1, 3, self.frame, "right entrance reveal")
        self.box(middle-upper_gap, -1, 2*upper_gap, 5, roof_level-1, 1, self.frame, "entrance lintel")
        self.box(middle-lower_gap, 2, 2*lower_gap, 1, body_base-1, 1, self.frame, "threshold")
        for offset, h in self.courses(roof_level-body_base):
            level = body_base + offset
            fraction = (offset + h/2) / (roof_level-body_base)
            half_opening = round(lower_gap + fraction*(upper_gap-lower_gap))
            color = self.roof if offset%15 == 0 else self.glass
            self.box(middle-half_opening, 5, 2*half_opening, 1, level, h, color, "recessed atrium")
            left = round(inset*(1-fraction))
            self.box(left, depth-1, width-2*left, 1, level, h, self.fin, "inferred rear")
            self.box(left, 5, 1, depth-6, level, h, self.fin, "inferred side")
            self.box(width-left-1, 5, 1, depth-6, level, h, self.fin, "inferred side")
        for level in range(body_base,roof_level,18):
            left = round(inset*(1-(level-body_base)/(roof_level-body_base)))+1
            self.box(left, 7, width-2*left, depth-8, level, 1, self.roof, "internal floors")
        self.box(0, -2, width, depth+2, roof_level, 1, self.roof, "inferred roof")
        self.box(0, -3, width, 1, roof_level, 1, self.fin, "copper parapet")
        return self.parts
