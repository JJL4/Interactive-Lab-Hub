"""Build the treasure chest base in the assembled coordinate system (mm)."""
import math
import bpy


def build_chest_base():
    def mesh(name, vertices, faces):
        data = bpy.data.meshes.new(name)
        data.from_pydata(vertices, [], faces)
        data.update()
        obj = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(obj)
        return obj

    def round_rectangle_prism(width, depth, radius, low, high):
        ring = []
        for corner, dx, dy in [(0, 1, 1), (1, -1, 1), (2, -1, -1), (3, 1, -1)]:
            for i in range(11):
                a = (corner + i/10) * math.pi / 2
                ring.append((dx*(width/2-radius) + radius*math.cos(a),
                             dy*(depth/2-radius) + radius*math.sin(a)))
        n = len(ring)
        verts = [(x, y, z) for z in (low, high) for x, y in ring]
        faces = [tuple(reversed(range(n))), tuple(range(n,n*2))]
        faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
        return mesh('rounded shell blank', verts, faces)

    def box(x0,x1,y0,y1,z0,z1):
        verts = [(x,y,z) for z in (z0,z1) for y in (y0,y1) for x in (x0,x1)]
        return mesh('rectangular tool',verts,[(0,2,3,1),(4,5,7,6),(0,1,5,4),(1,3,7,5),(3,2,6,7),(2,0,4,6)])

    def cylinder(center, radius, length, axis):
        rotation = {'X':(0,math.pi/2,0),'Y':(math.pi/2,0,0),'Z':(0,0,0)}[axis]
        bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=radius, depth=length,
                                            rotation=rotation, location=center)
        return bpy.context.object

    def yz_prism(x0,x1, yz):
        n = len(yz)
        verts = [(x,y,z) for x in (x0,x1) for y,z in yz]
        area = sum(y * yz[(i+1)%n][1] - z * yz[(i+1)%n][0] for i,(y,z) in enumerate(yz))
        faces = [tuple(reversed(range(n))), tuple(range(n,n*2))]
        faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
        if area < 0:
            faces = [tuple(reversed(face)) for face in faces]
        return mesh('swept hinge or slot',verts,faces)

    base = round_rectangle_prism(200,140,8,0,56)
    def boolean(operation, tool):
        modifier = base.modifiers.new('manufacturing geometry','BOOLEAN')
        modifier.operation = operation
        modifier.solver = 'EXACT'
        modifier.object = tool
        bpy.context.view_layer.objects.active = base
        bpy.ops.object.modifier_apply(modifier=modifier.name)
        bpy.data.objects.remove(tool,do_unlink=True)
    def add(o): boolean('UNION',o)
    def cut(o): boolean('DIFFERENCE',o)

    cut(round_rectangle_prism(194.4,134.4,5.2,3,57))
    # Shallow curved fingertip recess at the front rim of the lid.
    finger = cylinder((0,-68.6,56.5),1,7,'Y')
    finger.scale = (12.0,4.2,1.0)
    cut(finger)
    # Shallow parallel lines on front, echoing the wand's narrow rings.
    for zz in (7.0, 10.0):
        cut(box(-80,80,-70.3,-69.55,zz-0.45,zz+0.45))
    # Front corners and stars flank the central LED and finger notch.
    for xx in (-81,81):
        cut(box(xx-.5,xx+.5,-70.2,-69.55,14,43))
    for zz in (43,):
        for x0,x1 in [(-80,-18),(18,80)]:
            cut(box(x0,x1,-70.2,-69.55,zz-.45,zz+.45))
    def front_star(cx,cz,w,h):
        ring=[(cx,cz+h),(cx+1.1,cz+1.1),(cx+w,cz),(cx+1.1,cz-1.1),
              (cx,cz-h),(cx-1.1,cz-1.1),(cx-w,cz),(cx-1.1,cz+1.1)]
        vertices=[(x,y,z) for y in (-70.5,-69.55) for x,z in ring]
        n=len(ring)
        faces=[tuple(reversed(range(n))),tuple(range(n,n*2))]
        faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
        tool=mesh('front star',vertices,faces)
        import bmesh
        bm=bmesh.new();bm.from_mesh(tool.data);bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.to_mesh(tool.data);bm.free()
        cut(tool)
    for x,w,h in [(-47,8,8),(47,8,8),(-69,4,4),(69,4,4)]:
        front_star(x,26,w,h)
    # Shallow plank joints across the front, interrupted at star/LED and straps.
    # Separating grooves creates physical board courses while preserving wall thickness.
    for zz in (19,35,48):
        for x0,x1 in [(-90,-70),(-51,-16),(16,51),(70,90)]:
            cut(box(x0,x1,-70.35,-69.30,zz-.9,zz+.9))
    # Twin integral raised bands relate the case to its arched cover.
    for xx in (-61.5,61.5):
        add(box(xx-6.5,xx+6.5,-71.25,-68.9,1.5,55.1))
        # Rounded shallow rivets, printed as part of the case.
        for zz in (6,23,38,51):
            rivet=cylinder((xx,-71.15,zz),2.15,1.65,'Y')
            add(rivet)
    # Four locating pins pass into unoccupied mounting holes. Tape retains the PCB.
    for x in (-71.5,-22.5):
        for y in (-4.5,53.5):
            bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=4.0, radius2=3.0, depth=9.2, location=(x,y,7.4))
            add(bpy.context.object)
            add(cylinder((x,y,12.65),1.15,1.7,'Z'))
    # Two printable tape landing pads on the long edge, top flush with a
    # nominal 1.6 mm PCB. Exact GPIO/header/connectors require real test.
    for y in (-4.5,53.5):
        add(box(-18.6,-11.5,y-3.5,y+3.5,2.85,13.6))
    # Generous access for USB-C on the edge of the Pi, plus a rear drop-in cable notch.
    cut(box(-102,-96,29,58,5.0,26))
    cut(box(-10,10,66,72,28,58))
    # An array of short slots maintains stiffness and provides short bridge spans.
    for z in (13,20,27,34,41):
        for y in (-26,-8,10,28):
            cut(box(96,102,y-6.6,y+6.6,z-1.65,z+1.65))
    for z in (16,24,32,40):
        for y in (-26,-9,8):
            cut(box(-102,-96,y-6.0,y+6.0,z-1.5,z+1.5))
    # Speaker cradle stores the 84 x 43 broad face against the acoustic openings.
    # Corner stops allow 0.8 mm clearance on each side for the nominal enclosure.
    for y in (-39,39):
        add(box(56.8,59.2,y-3,y+3,2.85,7.5))
        add(box(92.8,95.2,y-3,y+3,2.85,7.5))
    for y0,y1 in [(-45.2,-42.8),(42.8,45.2)]:
        for x in (64,87):
            add(box(x-3,x+3,y0,y1,2.85,7.5))
    for y in (-31,31):
        # Feed ties through from below. Recess keeps the narrow strap off the desk.
        for x in (56.0,95.0):
            cut(box(x-1.2,x+1.2,y-2.15,y+2.15,-1,5))
        cut(box(54.7,96.3,y-2.25,y+2.25,-1,1.45))
    # Qwiic button: user supplied nominal 25 x 25 mm PCB and 8 mm cap,
    # roughly centred. The window is 10.4 mm, allowing ~1.2 mm radial shift.
    # PCB thickness, switch-body height and JST placement remain unverified.
    cut(cylinder((0,-68.5,26),5.2,7,'Y'))
    # Two low ledges catch the bottom edge and are attached to the wall/floor.
    # The nominal PCB bottom is z=13.5 mm, with its centre at the hole z=26.
    for side in (-1,1):
        x0,x1 = (6.4,9.2) if side==1 else (-9.2,-6.4)
        add(box(x0,x1,-67.4,-59.7,2.85,13.5))
        # Physical backstop rises only 0.8 mm above ledge and contacts a
        # short PCB lower edge, preventing button pushes moving the board.
        add(box(x0,x1,-60.35,-59.7,13.2,14.3))
    # Thin side supports define a 27.2 mm opening (1.1 mm each side).
    # They also create flat plastic tape landing zones at PCB back height.
    for side in (-1,1):
        x0,x1 = (13.6,19.7) if side==1 else (-19.7,-13.6)
        add(box(x0,x1,-67.4,-60.45,34.0,38.9))
    # Actual rear surface depth and whether tape can contact safe edges must
    # be checked on the physical Qwiic board before installation.
    # Self-supporting gussets connect the two outer knuckles to the rear wall.
    for x0,x1 in [(-80,-48),(48,80)]:
        add(yz_prism(x0,x1,[(68.2,43.0),(77.35,52.5),(77.35,54.5),
                              (74,55.5),(68.2,55.5)]))
        add(cylinder(((x0+x1)/2,74,56),4.6,x1-x0,'X'))
        cut(cylinder(((x0+x1)/2,74,56),2.3,x1-x0+2,'X'))
    # The lid knuckles rotate beside the rear wall. Relieve only their two spans.
    for hinge_left, hinge_right in [(-46.5,-17.5),(17.5,46.5)]:
        cut(cylinder(((hinge_left+hinge_right)/2,74,56),5.25,hinge_right-hinge_left,'X'))
    # Remove collinear coplanar fragments before STL triangulation.
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(base.data)
    bmesh.ops.dissolve_limit(bm,angle_limit=1e-6,verts=list(bm.verts),edges=list(bm.edges),use_dissolve_boundaries=False)
    bmesh.ops.triangulate(bm, faces=list(bm.faces), ngon_method='BEAUTY')
    bmesh.ops.dissolve_degenerate(bm, dist=0.00005, edges=list(bm.edges))
    bm.to_mesh(base.data)
    bm.free()
    base.name = 'Base_Box'
    base['print_rotation_deg'] = [0,0,0]
    return base

build_chest_base()
