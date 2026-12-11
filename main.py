"""A very small, dependency-free illustration renderer for Midnight Gains.

The PNG output is deterministic, with identical bytes on every run.
"""

import math
import os
import struct
import zlib


SIZE = 1024
SCALE = 2
INK = (47, 34, 39)


def mix(first, second, amount):
    amount = max(0.0, min(1.0, amount))
    return tuple(round(start + (finish - start) * amount)
                 for start, finish in zip(first, second))


class Path:
    def __init__(self, horizontal, vertical):
        self.points = [(horizontal, vertical)]

    def line(self, horizontal, vertical):
        self.points.append((horizontal, vertical))
        return self

    def curve(self, first_x, first_y, second_x, second_y, end_x, end_y,
              steps=24):
        start_x, start_y = self.points[-1]
        for step in range(1, steps + 1):
            amount = step / steps
            inverse = 1.0 - amount
            self.points.append((
                inverse ** 3 * start_x + 3 * inverse ** 2 * amount * first_x
                + 3 * inverse * amount ** 2 * second_x + amount ** 3 * end_x,
                inverse ** 3 * start_y + 3 * inverse ** 2 * amount * first_y
                + 3 * inverse * amount ** 2 * second_y + amount ** 3 * end_y,
            ))
        return self


class Canvas:
    def __init__(self):
        self.width = SIZE * SCALE
        self.height = SIZE * SCALE
        self.stride = self.width * 3
        self.pixels = bytearray(self.stride * self.height)

    def rectangle(self, left, top, width, height, color, bottom=None):
        start_x = max(0, round(left * SCALE))
        end_x = min(self.width, round((left + width) * SCALE))
        start_y = max(0, round(top * SCALE))
        end_y = min(self.height, round((top + height) * SCALE))
        if end_x <= start_x or end_y <= start_y:
            return
        solid_row = bytes(color) * (end_x - start_x)
        for vertical in range(start_y, end_y):
            if bottom is not None:
                amount = (vertical - start_y) / max(1, end_y - start_y - 1)
                solid_row = bytes(mix(color, bottom, amount)) * (end_x - start_x)
            offset = vertical * self.stride + start_x * 3
            self.pixels[offset:offset + len(solid_row)] = solid_row

    def polygon(self, points, color, bottom=None):
        vertices = [(horizontal * SCALE, vertical * SCALE)
                    for horizontal, vertical in points]
        minimum = min(vertical for _, vertical in vertices)
        maximum = max(vertical for _, vertical in vertices)
        start_y = max(0, math.ceil(minimum - 0.5))
        end_y = min(self.height, math.ceil(maximum - 0.5))
        edges = list(zip(vertices, vertices[1:] + vertices[:1]))
        for vertical in range(start_y, end_y):
            sample_y = vertical + 0.5
            intersections = []
            for (first_x, first_y), (second_x, second_y) in edges:
                if ((first_y <= sample_y < second_y)
                        or (second_y <= sample_y < first_y)):
                    intersections.append(first_x + (sample_y - first_y)
                                         * (second_x - first_x)
                                         / (second_y - first_y))
            intersections.sort()
            row_color = color if bottom is None else mix(
                color, bottom, (sample_y - minimum) / max(1, maximum - minimum))
            packed = bytes(row_color)
            for pair in range(0, len(intersections) - 1, 2):
                start_x = max(0, math.ceil(intersections[pair] - 0.5))
                end_x = min(self.width, math.ceil(intersections[pair + 1] - 0.5))
                if end_x > start_x:
                    offset = vertical * self.stride + start_x * 3
                    self.pixels[offset:offset + (end_x - start_x) * 3] = (
                        packed * (end_x - start_x))

    def ellipse(self, center_x, center_y, radius_x, radius_y, color, bottom=None):
        center_x *= SCALE
        center_y *= SCALE
        radius_x *= SCALE
        radius_y *= SCALE
        start_y = max(0, math.ceil(center_y - radius_y - 0.5))
        end_y = min(self.height, math.ceil(center_y + radius_y - 0.5))
        for vertical in range(start_y, end_y):
            normalized = (vertical + 0.5 - center_y) / radius_y
            reach = radius_x * math.sqrt(max(0, 1 - normalized * normalized))
            start_x = max(0, math.ceil(center_x - reach - 0.5))
            end_x = min(self.width, math.ceil(center_x + reach - 0.5))
            row_color = color if bottom is None else mix(
                color, bottom, (normalized + 1) / 2)
            if end_x > start_x:
                offset = vertical * self.stride + start_x * 3
                self.pixels[offset:offset + (end_x - start_x) * 3] = (
                    bytes(row_color) * (end_x - start_x))

    def circle(self, center_x, center_y, radius, color, bottom=None):
        self.ellipse(center_x, center_y, radius, radius, color, bottom)

    def rounded_rectangle(self, left, top, width, height, radius, color,
                          bottom=None):
        bend = radius * 0.55228475
        right = left + width
        lower = top + height
        outline = Path(left + radius, top).line(right - radius, top)
        outline.curve(right - radius + bend, top, right, top + radius - bend,
                      right, top + radius, steps=10)
        outline.line(right, lower - radius).curve(
            right, lower - radius + bend, right - radius + bend, lower,
            right - radius, lower, steps=10)
        outline.line(left + radius, lower).curve(
            left + radius - bend, lower, left, lower - radius + bend,
            left, lower - radius, steps=10)
        outline.line(left, top + radius).curve(
            left, top + radius - bend, left + radius - bend, top,
            left + radius, top, steps=10)
        self.polygon(outline.points, color, bottom)

    def stroke(self, points, color, width):
        radius = width / 2
        for (start_x, start_y), (end_x, end_y) in zip(points, points[1:]):
            length = math.hypot(end_x - start_x, end_y - start_y)
            if length == 0:
                continue
            normal_x = -(end_y - start_y) * radius / length
            normal_y = (end_x - start_x) * radius / length
            self.polygon([
                (start_x + normal_x, start_y + normal_y),
                (end_x + normal_x, end_y + normal_y),
                (end_x - normal_x, end_y - normal_y),
                (start_x - normal_x, start_y - normal_y),
            ], color)
        for center_x, center_y in points:
            self.circle(center_x, center_y, radius, color)

    def glow(self, center_x, center_y, radius_x, radius_y, color, opacity):
        center_x *= SCALE
        center_y *= SCALE
        radius_x *= SCALE
        radius_y *= SCALE
        start_y = max(0, math.ceil(center_y - radius_y))
        end_y = min(self.height, math.ceil(center_y + radius_y))
        peak = int(opacity * 256)
        pixel_data = self.pixels
        red, green, blue = color
        for vertical in range(start_y, end_y):
            normalized_y = (vertical + 0.5 - center_y) / radius_y
            remaining = 1 - normalized_y * normalized_y
            reach = radius_x * math.sqrt(max(0, remaining))
            start_x = max(0, math.ceil(center_x - reach))
            end_x = min(self.width, math.ceil(center_x + reach))
            offset = vertical * self.stride + start_x * 3
            for horizontal in range(start_x, end_x):
                normalized_x = (horizontal + 0.5 - center_x) / radius_x
                falloff = max(0, remaining - normalized_x * normalized_x)
                alpha = int(peak * falloff * falloff)
                inverse = 256 - alpha
                pixel_data[offset] = (pixel_data[offset] * inverse
                                      + red * alpha + 128) >> 8
                pixel_data[offset + 1] = (pixel_data[offset + 1] * inverse
                                          + green * alpha + 128) >> 8
                pixel_data[offset + 2] = (pixel_data[offset + 2] * inverse
                                          + blue * alpha + 128) >> 8
                offset += 3

    def downsample(self):
        result = bytearray(SIZE * SIZE * 3)
        for vertical in range(SIZE):
            offset = vertical * 2 * self.stride
            upper = self.pixels[offset:offset + self.stride]
            lower = self.pixels[offset + self.stride:offset + self.stride * 2]
            target = vertical * SIZE * 3
            for source in range(0, self.stride, 6):
                result[target] = (upper[source] + upper[source + 3]
                                  + lower[source] + lower[source + 3] + 2) // 4
                result[target + 1] = (upper[source + 1] + upper[source + 4]
                                      + lower[source + 1]
                                      + lower[source + 4] + 2) // 4
                result[target + 2] = (upper[source + 2] + upper[source + 5]
                                      + lower[source + 2]
                                      + lower[source + 5] + 2) // 4
                target += 3
        return result


def draw_background(canvas):
    for vertical in range(SIZE):
        row = bytearray(SIZE * SCALE * 3)
        height_fraction = vertical / SIZE
        beam_width = 49 + max(0, vertical - 91) * 0.43
        beam_fade = max(0, 1 - max(0, vertical - 105) / 1300)
        lamp_height = ((vertical - 97) / 145) ** 2
        for horizontal in range(SIZE):
            distance_x = horizontal - 512
            ambient = max(0, 1 - (distance_x / 610) ** 2
                          - ((vertical - 430) / 900) ** 2)
            beam = max(0, 1 - (distance_x / beam_width) ** 2)
            beam = beam * beam * beam_fade if vertical >= 87 else 0
            lamp = max(0, 1 - (distance_x / 165) ** 2 - lamp_height) ** 3
            color = (
                round(10 + 7 * ambient + 42 * beam + 67 * lamp),
                round(22 + 13 * ambient + 30 * beam + 41 * lamp),
                round(39 + 18 * ambient - 2 * height_fraction
                      + 7 * beam + 12 * lamp),
            )
            offset = horizontal * 6
            row[offset:offset + 6] = bytes(color) * 2
        offset = vertical * 2 * canvas.stride
        canvas.pixels[offset:offset + canvas.stride] = row
        canvas.pixels[offset + canvas.stride:offset + canvas.stride * 2] = row

    canvas.polygon([(0, 0), (78, 82), (78, 973), (0, 1024)],
                   (13, 25, 41), (9, 20, 35))
    canvas.polygon([(1024, 0), (946, 82), (946, 973), (1024, 1024)],
                   (17, 31, 47), (10, 21, 36))
    canvas.polygon([(0, 0), (1024, 0), (946, 82), (78, 82)],
                   (10, 20, 34), (22, 36, 49))
    canvas.stroke([(78, 88), (78, 969)], (30, 47, 64), 4)
    canvas.stroke([(946, 88), (946, 969)], (32, 49, 65), 4)
    canvas.rounded_rectangle(36, 39, 13, 930, 6, (24, 39, 56))
    canvas.rounded_rectangle(975, 39, 13, 930, 6, (26, 42, 58))

    canvas.rectangle(80, 597, 864, 25, (8, 19, 32), (16, 30, 46))
    canvas.rectangle(79, 588, 866, 8, (53, 76, 94), (29, 48, 67))
    canvas.rectangle(79, 587, 866, 2, (85, 105, 116))
    canvas.polygon([(79, 889), (945, 889), (978, 945), (46, 945)],
                   (23, 39, 51), (34, 49, 58))
    canvas.glow(512, 923, 333, 67, (187, 139, 66), 0.28)
    canvas.glow(512, 927, 225, 35, (243, 180, 79), 0.16)
    canvas.rectangle(47, 946, 930, 29, (29, 45, 61), (12, 25, 41))
    canvas.rectangle(47, 940, 930, 6, (71, 88, 96), (37, 57, 71))
    canvas.rectangle(79, 975, 866, 49, (11, 23, 39), (9, 19, 33))


def draw_lamp(canvas):
    canvas.glow(512, 95, 117, 102, (255, 197, 100), 0.26)
    canvas.glow(512, 95, 62, 64, (255, 209, 116), 0.28)
    canvas.rounded_rectangle(466, 41, 92, 23, 11, (8, 19, 31))
    canvas.rounded_rectangle(473, 43, 78, 20, 9, (59, 65, 59), (30, 43, 47))
    canvas.rounded_rectangle(494, 59, 36, 20, 6, (104, 95, 70), (68, 67, 57))
    canvas.ellipse(512, 87, 23, 25, (255, 217, 126), (255, 180, 58))
    canvas.ellipse(508, 82, 14, 18, (255, 243, 191), (255, 220, 139))
    canvas.glow(512, 100, 41, 35, (255, 217, 131), 0.24)


def sleepy_eye(canvas, center_x, center_y, width, color, thickness=4):
    eye = Path(center_x - width / 2, center_y).curve(
        center_x - width / 3, center_y + 7,
        center_x + width / 3, center_y + 7,
        center_x + width / 2, center_y, steps=14)
    canvas.stroke(eye.points, color, thickness)


def draw_sleepers(canvas):
    canvas.glow(161, 587, 79, 15, (4, 12, 23), 0.7)
    carton = [(106, 470), (132, 430), (187, 430), (216, 466),
              (216, 585), (106, 585)]
    canvas.polygon(carton, (24, 41, 58))
    canvas.polygon([(112, 473), (183, 473), (183, 579), (112, 579)],
                   (131, 149, 163), (86, 111, 134))
    canvas.polygon([(186, 473), (210, 467), (210, 578), (186, 579)],
                   (87, 111, 134), (57, 83, 108))
    canvas.polygon([(112, 469), (137, 435), (160, 465), (181, 469)],
                   (138, 154, 165), (108, 132, 152))
    canvas.polygon([(141, 435), (183, 435), (209, 464), (187, 469),
                    (160, 465)], (94, 118, 140))
    sleepy_eye(canvas, 132, 512, 17, (30, 50, 69))
    sleepy_eye(canvas, 164, 512, 17, (30, 50, 69))
    canvas.ellipse(149, 542, 4, 5, (50, 73, 93))
    cap = Path(124, 439).curve(136, 422, 143, 392, 168, 394)
    cap.curve(191, 392, 203, 408, 205, 423)
    cap.curve(196, 414, 187, 416, 179, 427).line(183, 443)
    canvas.polygon(cap.points, (39, 55, 84))
    cap_inner = Path(130, 437).curve(141, 417, 148, 399, 168, 400)
    cap_inner.curve(183, 399, 194, 406, 198, 416)
    cap_inner.curve(186, 411, 177, 425, 176, 439)
    canvas.polygon(cap_inner.points, (82, 99, 135), (56, 76, 110))
    canvas.rounded_rectangle(119, 436, 69, 16, 7, (39, 55, 78))
    canvas.rounded_rectangle(124, 438, 60, 10, 5, (111, 128, 151))
    canvas.circle(205, 424, 10, (42, 58, 81))
    canvas.circle(204, 422, 7, (138, 152, 164), (96, 118, 141))

    canvas.glow(864, 589, 68, 13, (4, 12, 23), 0.7)
    egg = Path(864, 480).curve(840, 480, 817, 526, 818, 552)
    egg.curve(819, 579, 838, 592, 864, 592)
    egg.curve(890, 592, 908, 578, 908, 552)
    egg.curve(907, 525, 887, 480, 864, 480)
    canvas.polygon(egg.points, (25, 43, 62))
    egg_inner = Path(864, 485).curve(844, 485, 822, 529, 823, 551)
    egg_inner.curve(824, 575, 841, 586, 864, 586)
    egg_inner.curve(887, 586, 902, 574, 902, 551)
    egg_inner.curve(901, 529, 883, 485, 864, 485)
    canvas.polygon(egg_inner.points, (143, 158, 169), (91, 116, 138))
    canvas.glow(848, 514, 15, 24, (183, 191, 190), 0.22)
    sleepy_eye(canvas, 847, 539, 17, (34, 54, 75))
    sleepy_eye(canvas, 879, 539, 17, (34, 54, 75))
    canvas.ellipse(864, 564, 4, 5, (54, 77, 98))


def draw_limbs(canvas):
    canvas.glow(513, 931, 174, 24, (9, 15, 23), 0.7)
    canvas.glow(522, 915, 206, 33, (10, 17, 25), 0.35)
    for points in (
            [(492, 840), (473, 916), (450, 924)],
            [(533, 841), (552, 916), (576, 924)]):
        canvas.stroke(points, INK, 21)
        canvas.stroke(points, (224, 153, 64), 12)
    canvas.stroke([(447, 926), (475, 926)], INK, 15)
    canvas.stroke([(550, 926), (579, 926)], INK, 15)
    canvas.stroke([(450, 923), (473, 923)], (246, 180, 77), 7)
    canvas.stroke([(553, 923), (576, 923)], (246, 180, 77), 7)
    left_arm = Path(313, 445).curve(284, 432, 240, 415, 240, 389)
    left_arm.curve(241, 355, 305, 260, 366, 222)
    right_arm = Path(711, 445).curve(740, 432, 784, 415, 784, 389)
    right_arm.curve(783, 355, 719, 260, 658, 222)
    for arm in (left_arm, right_arm):
        canvas.stroke(arm.points, INK, 22)
        canvas.stroke(arm.points, (236, 170, 76), 13)
    highlight = Path(249, 384).curve(254, 352, 309, 270, 358, 235)
    canvas.stroke(highlight.points, (255, 211, 115), 3)
    highlight = Path(775, 384).curve(770, 352, 715, 270, 666, 235)
    canvas.stroke(highlight.points, (255, 211, 115), 3)


def draw_barbell(canvas):
    canvas.glow(512, 248, 197, 21, (14, 22, 29), 0.28)
    canvas.glow(302, 257, 52, 19, (12, 19, 30), 0.32)
    canvas.glow(722, 257, 52, 19, (12, 19, 30), 0.32)
    canvas.stroke([(302, 220), (722, 220)], (26, 31, 40), 21)
    canvas.stroke([(304, 219), (720, 219)], (133, 159, 165), 12)
    canvas.stroke([(306, 215), (718, 215)], (221, 220, 180), 3)
    for center_x in (338, 686):
        canvas.rounded_rectangle(center_x - 6, 204, 12, 31, 4, (28, 36, 47))
        canvas.rounded_rectangle(center_x - 3, 207, 6, 24, 2, (158, 175, 173))
    for center_x in (302, 722):
        stem = Path(center_x - 1, 181).curve(
            center_x - 13, 165, center_x - 2, 156,
            center_x + 8, 163, steps=14)
        canvas.stroke(stem.points, (22, 37, 39), 8)
        canvas.stroke(stem.points, (115, 145, 80), 4)
        leaf = Path(center_x + 3, 169).curve(
            center_x + 5, 157, center_x + 18, 157, center_x + 22, 161)
        leaf.curve(center_x + 20, 172, center_x + 10, 176,
                   center_x + 3, 169)
        canvas.polygon(leaf.points, (91, 122, 74))
        canvas.circle(center_x, 220, 46, (30, 26, 47))
        canvas.circle(center_x, 218, 41, (139, 91, 148), (67, 39, 83))
        canvas.glow(center_x - 12, 201, 26, 23, (212, 172, 206), 0.38)
        shine = Path(center_x - 25, 208).curve(
            center_x - 23, 196, center_x - 15, 190,
            center_x - 7, 190, steps=14)
        canvas.stroke(shine.points, (204, 167, 198), 4)
        canvas.ellipse(center_x + 11, 242, 16, 5, (79, 43, 90))
    for center_x in (366, 658):
        canvas.circle(center_x, 221, 18, INK)
        canvas.circle(center_x, 220, 13, (255, 205, 109), (218, 143, 56))
        canvas.stroke([(center_x - 5, 211), (center_x - 5, 220)],
                      (145, 85, 39), 3)
        canvas.stroke([(center_x + 2, 211), (center_x + 2, 219)],
                      (145, 85, 39), 3)


def draw_pizza(canvas):
    silhouette = Path(267, 335).curve(274, 321, 288, 320, 308, 327)
    silhouette.line(724, 327).curve(746, 321, 764, 328, 762, 349)
    silhouette.line(537, 882).curve(527, 907, 500, 907, 488, 883)
    silhouette.line(265, 357).curve(261, 347, 263, 340, 267, 335)
    canvas.polygon(silhouette.points, INK)
    sauce = Path(280, 343).curve(414, 318, 615, 321, 747, 344)
    sauce.line(530, 878).curve(522, 895, 507, 895, 500, 877)
    sauce.line(278, 357)
    canvas.polygon(sauce.points, (189, 74, 47), (162, 62, 39))
    cheese = Path(293, 348).curve(428, 325, 606, 327, 730, 348)
    cheese.curve(736, 350, 741, 356, 736, 368)
    cheese.line(667, 532).curve(662, 545, 651, 544, 650, 552)
    cheese.curve(649, 561, 658, 563, 652, 577)
    cheese.line(526, 866).curve(521, 882, 509, 883, 502, 867)
    cheese.line(423, 686).curve(417, 677, 425, 670, 420, 663)
    cheese.curve(416, 657, 407, 659, 402, 648)
    cheese.line(286, 371).curve(281, 359, 285, 351, 293, 348)
    canvas.polygon(cheese.points, (255, 209, 102), (242, 158, 69))
    side_shade = Path(729, 365).line(525, 865)
    side_shade.curve(521, 880, 513, 883, 509, 875)
    side_shade.line(702, 385)
    canvas.polygon(side_shade.points, (236, 158, 65), (222, 130, 56))
    edge_light = Path(297, 386).curve(328, 458, 351, 508, 376, 567)
    canvas.stroke(edge_light.points, (255, 222, 133), 6)
    canvas.ellipse(505, 396, 15, 7, (255, 218, 121))
    canvas.ellipse(390, 513, 9, 5, (229, 147, 60))
    canvas.ellipse(595, 520, 7, 5, (239, 170, 69))
    canvas.ellipse(449, 612, 9, 5, (255, 203, 95))
    canvas.ellipse(566, 624, 10, 6, (224, 142, 56))
    canvas.ellipse(484, 638, 6, 4, (255, 210, 108))

    crust = Path(282, 310).curve(405, 283, 617, 283, 741, 310)
    crust.curve(765, 315, 782, 336, 771, 357)
    crust.curve(761, 379, 743, 384, 721, 374)
    crust.curve(591, 348, 430, 348, 304, 374)
    crust.curve(281, 384, 260, 377, 252, 356)
    crust.curve(244, 335, 259, 316, 282, 310)
    canvas.polygon(crust.points, INK)
    crust_inner = Path(285, 317).curve(410, 292, 614, 292, 737, 317)
    crust_inner.curve(757, 321, 770, 337, 763, 352)
    crust_inner.curve(756, 368, 742, 374, 725, 366)
    crust_inner.curve(595, 340, 430, 340, 301, 366)
    crust_inner.curve(284, 374, 270, 367, 262, 351)
    crust_inner.curve(256, 336, 268, 322, 285, 317)
    canvas.polygon(crust_inner.points, (237, 174, 84), (139, 90, 43))
    bread_highlight = Path(283, 326).curve(406, 300, 615, 300, 741, 326)
    canvas.stroke(bread_highlight.points, (255, 207, 119), 8)
    bread_bottom = Path(288, 360).curve(427, 329, 597, 330, 737, 360)
    canvas.stroke(bread_bottom.points, (153, 89, 38), 5)
    for center_x, center_y, angle in ((339, 328, -9), (447, 315, -4),
                                      (568, 316, 5), (676, 328, 10)):
        score = Path(center_x - 5, center_y - 7).curve(
            center_x + 6, center_y - 4, center_x + 6 + angle / 3,
            center_y + 4, center_x + 8, center_y + 9, steps=12)
        canvas.stroke(score.points, (166, 103, 43), 5)

    for center_x, center_y, radius in ((403, 429, 46), (622, 430, 46),
                                      (510, 562, 45)):
        canvas.ellipse(center_x + 3, center_y + 5, radius + 3, radius + 2,
                       (205, 127, 50))
        canvas.circle(center_x, center_y, radius, (128, 34, 46))
        canvas.circle(center_x - 1, center_y - 2, radius - 4,
                      (194, 55, 67), (155, 23, 50))
        highlight = Path(center_x - radius + 10, center_y - 9).curve(
            center_x - radius + 16, center_y - 29, center_x + 2,
            center_y - radius + 4, center_x + 16,
            center_y - radius + 14, steps=18)
        canvas.stroke(highlight.points, (216, 87, 78), 4)
        canvas.circle(center_x - 12, center_y - 5, 4, (231, 131, 95))
        canvas.circle(center_x + 16, center_y + 6, 5, (133, 28, 47))
        canvas.circle(center_x - 7, center_y + 23, 4, (133, 28, 47))
        canvas.circle(center_x + 13, center_y - 18, 3, (232, 129, 93))


def draw_face(canvas):
    for center_x in (478, 546):
        canvas.ellipse(center_x, 705, 25, 29, (140, 81, 37))
        canvas.ellipse(center_x, 701, 24, 27, INK)
        canvas.ellipse(center_x, 699, 19, 22, (255, 242, 197))
        pupil_x = center_x + (4 if center_x < 512 else -4)
        canvas.ellipse(pupil_x, 695, 10, 13, (24, 31, 40))
        canvas.circle(pupil_x - 3, 690, 3, (255, 249, 221))
    canvas.stroke([(456, 660), (495, 674)], INK, 10)
    canvas.stroke([(530, 674), (568, 660)], INK, 10)
    mouth = Path(486, 769).curve(487, 750, 497, 743, 512, 743)
    mouth.curve(528, 743, 537, 751, 538, 769)
    mouth.curve(531, 782, 496, 782, 486, 769)
    canvas.polygon(mouth.points, (121, 64, 35))
    mouth_inner = Path(491, 768).curve(493, 750, 500, 748, 512, 748)
    mouth_inner.curve(524, 748, 531, 753, 533, 768)
    mouth_inner.curve(525, 777, 499, 777, 491, 768)
    canvas.polygon(mouth_inner.points, (61, 33, 40))
    canvas.polygon([(497, 752), (526, 752), (529, 759), (494, 759)],
                   (255, 231, 173))
    canvas.ellipse(514, 772, 12, 4, (187, 83, 72))
    canvas.stroke([(484, 755), (478, 765)], (157, 89, 38), 3)
    canvas.stroke([(540, 755), (546, 765)], (157, 89, 38), 3)

    droplet = Path(632, 656).curve(638, 670, 659, 679, 658, 694)
    droplet.curve(657, 708, 642, 714, 632, 706)
    droplet.curve(620, 698, 623, 683, 632, 656)
    canvas.polygon(droplet.points, (28, 56, 77))
    droplet_inner = Path(633, 667).curve(638, 678, 654, 684, 653, 694)
    droplet_inner.curve(652, 704, 643, 707, 636, 702)
    droplet_inner.curve(627, 697, 630, 683, 633, 667)
    canvas.polygon(droplet_inner.points, (170, 228, 232), (83, 162, 194))
    canvas.stroke(Path(633, 683).curve(630, 692, 633, 697, 637, 698,
                                      steps=10).points,
                  (218, 247, 237), 3)


def draw_crumbs(canvas):
    for center_x, center_y, width in ((350, 926, 9), (397, 914, 6),
                                      (639, 927, 8), (680, 918, 5),
                                      (716, 933, 7)):
        canvas.glow(center_x + 2, center_y + 4, width + 4, 4,
                    (7, 14, 23), 0.55)
        canvas.polygon([(center_x - width / 2, center_y + 2),
                        (center_x - width / 3, center_y - 4),
                        (center_x + width / 3, center_y - 3),
                        (center_x + width / 2, center_y + 2)],
                       (188, 127, 57))
        canvas.stroke([(center_x - 2, center_y - 3),
                       (center_x + 1, center_y - 3)], (240, 182, 87), 2)


def png_chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))


def encode_png(pixels):
    stride = SIZE * 3
    filtered = bytearray()
    for vertical in range(SIZE):
        row = pixels[vertical * stride:(vertical + 1) * stride]
        filtered.append(1)
        filtered.extend(row[:3])
        filtered.extend((row[index] - row[index - 3]) & 255
                        for index in range(3, stride))
    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
            + png_chunk(b"IDAT", zlib.compress(filtered, 9))
            + png_chunk(b"IEND", b""))


def main():
    canvas = Canvas()
    draw_background(canvas)
    draw_lamp(canvas)
    draw_sleepers(canvas)
    draw_limbs(canvas)
    draw_barbell(canvas)
    draw_pizza(canvas)
    draw_face(canvas)
    draw_crumbs(canvas)
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, "entry.png")
    with open(output_path, "wb") as output_file:
        output_file.write(encode_png(canvas.downsample()))
    print("Rendered 1024x1024: " + output_path)


if __name__ == "__main__":
    main()
