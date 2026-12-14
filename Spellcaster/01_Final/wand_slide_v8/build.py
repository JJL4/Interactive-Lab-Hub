import bpy
import math
from mathutils import Vector
from pathlib import Path

# Dimensions in millimetres. Fits common 180 mm beds when printed separately.
HANDLE_LENGTH = 120
HANDLE_WIDTH = 36
HANDLE_HEIGHT = 36
END_RADIUS = 5
CAVITY_START = 29
CAVITY_END = 97
CAVITY_WIDTH = 24
CAVITY_HALF_DEPTH = 9
CABLE_DIAMETER = 6.4
SOCKET_DEPTH = 19.2
SOCKET_DIAMETER = 12.6
PEG_LENGTH = 18
PEG_DIAMETER = 12
SHAFT_LENGTH = 220
SHAFT_TIP_DIAMETER = 6
# Prototype is based on the user's reported 25.4 x 12.7 mm board.
# 1.6 mm is a PCB-thickness assumption; verify physical thickness and edge clearance.
BOARD_LENGTH = 25.0
BOARD_WIDTH = 18.0
PCB_THICKNESS = 1.6
# The shell and latch slots limit this design to small board sizes.
if not (22 <= BOARD_LENGTH <= 28 and 11 <= BOARD_WIDTH <= 19 and 1.0 <= PCB_THICKNESS <= 2.0):
    raise ValueError('Board outside the current shell design; redesign and validate the holder.')
OUTPUT = Path.cwd() / 'outputs' / 'wand_slide_v8'

bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
OUTPUT.mkdir(parents=True,exist_ok=True)
bpy.context.scene.unit_settings.system='METRIC'
# Mesh coordinates in mm. Model STL exports are numeric millimetres.
bpy.context.scene.unit_settings.scale_length=0.001

def cube(name,center,dimensions):
    bpy.ops.mesh.primitive_cube_add(size=1,location=center)
    o=bpy.context.object; o.name=name
    o.dimensions=dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return o

def cylinder(name,center,radius,depth,axis='Z',vertices=64):
    rot=(0, math.pi/2, 0) if axis=='X' else (0,0,0)
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices,radius=radius,depth=depth,location=center,rotation=rot)
    o=bpy.context.object;o.name=name
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return o

def apply_boolean(target,tool,operation):
    bpy.context.view_layer.objects.active=target
    m=target.modifiers.new('manufacturing cut','BOOLEAN')
    m.operation=operation
    m.solver='EXACT'
    m.object=tool
    bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.data.objects.remove(tool,do_unlink=True)

def rounded_body(top):
    import bmesh
    rings = [(0,18), (6.5,18), (7.5,17.4), (8.5,18),
             (10.5,18), (11.5,17.4), (12.5,18),
             (107.5,18), (108.5,17.4), (109.5,18),
             (111.5,18), (112.5,17.4), (113.5,18), (120,18)]
    count=65
    angles=[math.pi*i/(count-1) for i in range(count)]
    if not top: angles=[-x for x in angles]
    vertices=[(x, radius*math.cos(a), 0 if i in (0,count-1) else radius*math.sin(a))
              for x,radius in rings for i,a in enumerate(angles)]
    faces=[tuple(reversed(range(count)))]
    for k in range(len(rings)-1):
        for i in range(count):
            j=(i+1)%count
            faces.append((k*count+i, k*count+j, (k+1)*count+j, (k+1)*count+i))
    faces.append(tuple((len(rings)-1)*count+i for i in range(count)))
    mesh=bpy.data.meshes.new('grooved cylinder')
    mesh.from_pydata(vertices, [], faces);mesh.update()
    bm=bmesh.new();bm.from_mesh(mesh);bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(mesh);bm.free()
    obj=bpy.data.objects.new('body',mesh);bpy.context.collection.objects.link(obj)
    return obj

def engraved_star(obj):
    points = [(60, 5.1), (61.1, 1.1), (66, 0), (61.1, -1.1),
              (60, -5.1), (58.9, -1.1), (54, 0), (58.9, 1.1)]
    vertices = [(x, y, z) for z in (17.10,19.0) for x, y in points]
    n = len(points)
    faces = [tuple(reversed(range(n))), tuple(range(n, n*2))]
    faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
    mesh = bpy.data.meshes.new('star cutter')
    mesh.from_pydata(vertices, [], faces);mesh.update()
    import bmesh
    bm=bmesh.new();bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(mesh);bm.free()
    cutter = bpy.data.objects.new('star cutter', mesh)
    bpy.context.collection.objects.link(cutter)
    apply_boolean(obj, cutter, 'DIFFERENCE')

def shell(top):
    obj=rounded_body(top)
    obj.name='grip_top' if top else 'grip_bottom'
    # Use one half of the external profile, closed along its split line.
    pass
    cavity=cube('sensor cavity',((CAVITY_START+CAVITY_END)/2,0,0),
                (CAVITY_END-CAVITY_START,CAVITY_WIDTH,2*CAVITY_HALF_DEPTH))
    apply_boolean(obj,cavity,'DIFFERENCE')
    cable=cylinder('cable passage',((CAVITY_END+HANDLE_LENGTH+2)/2,0,0),
                   CABLE_DIAMETER/2,HANDLE_LENGTH+2-CAVITY_END,'X')
    apply_boolean(obj,cable,'DIFFERENCE')
    socket=cylinder('shaft socket',(SOCKET_DEPTH/2-.5,0,0),SOCKET_DIAMETER/2,SOCKET_DEPTH+1,'X')
    apply_boolean(obj,socket,'DIFFERENCE')
    # Captive shaft collar prevents withdrawal once the shells are closed.
    collar=cylinder('shaft collar recess',(10,0,0),7.8,2.5,'X')
    apply_boolean(obj,collar,'DIFFERENCE')
    # Four internal cantilevers and matching accessible release windows.
    for x in (37, 85):
        for side in (-1, 1):
            if not top:
                socket = cube('snap entry channel', (x,side*12.75,-4.1), (4.8,1.55,8.4))
                apply_boolean(obj,socket,'DIFFERENCE')
                pocket = cube('snap undercut', (x,side*14.0,-6.75), (4.8,1.0,1.3))
                apply_boolean(obj,pocket,'DIFFERENCE')
                release = cube('snap release window', (x,side*17.0,-6.7), (2.0,7.5,1.3))
                apply_boolean(obj,release,'DIFFERENCE')
            else:
                tab = cube('snap cantilever', (x,side*12.9,-3.5), (4.0,0.9,8.0))
                apply_boolean(obj,tab,'UNION')
                yz=[(13.22,-7.5),(13.48,-7.5),(13.88,-6.25),(13.22,-6.25)]
                verts=[(x+dx,side*y,z) for dx in (-1.9,1.9) for y,z in yz]
                faces=[(0,3,2,1),(4,5,6,7)]+[(i,(i+1)%4,(i+1)%4+4,i+4) for i in range(4)]
                mesh=bpy.data.meshes.new('snap hook');mesh.from_pydata(verts,[],faces);mesh.update()
                hook=bpy.data.objects.new('snap hook',mesh);bpy.context.collection.objects.link(hook)
                bpy.ops.object.select_all(action='DESELECT');hook.select_set(True);bpy.context.view_layer.objects.active=hook
                bpy.ops.object.mode_set(mode='EDIT');bpy.ops.mesh.select_all(action='SELECT');bpy.ops.mesh.normals_make_consistent(inside=False);bpy.ops.object.mode_set(mode='OBJECT')
                apply_boolean(obj,hook,'UNION')
    if not top:
        # A pair of narrow ledges supports the PCB only along its long edges.
        for side in (-1, 1):
            support = cube('edge support', (60, side*(BOARD_WIDTH/2-0.5), -8.35), (BOARD_LENGTH+0.4, 1.8, 1.5))
            apply_boolean(obj, support, 'UNION')
            guide = cube('side guide', (60, side*(BOARD_WIDTH/2+1.0), -8.15), (BOARD_LENGTH+0.4, 1.4, 1.9))
            apply_boolean(obj, guide, 'UNION')
            # Four small end stops leave the center of the ends open for JST.
            for x in (60-BOARD_LENGTH/2-1.1, 60+BOARD_LENGTH/2+1.1):
                stop = cube('end stop', (x, side*(BOARD_WIDTH/2-0.55), -8.12), (1.6, 1.8, 1.96))
                apply_boolean(obj, stop, 'UNION')

        # Two open-ended tracks hold the removable frame. The opening is at x=80.
        for side in (-1, 1):
            rail=cube('slide rail',(63.0, side*10.85, -4.05),(34,2.4,8.9))
            apply_boolean(obj,rail,'UNION')
            slot=cube('slide track',(63.1,side*10.60,-1.2),(34.2,1.9,2.0))
            apply_boolean(obj,slot,'DIFFERENCE')
    if top:
        # Provide clearance for the high edge of each guide rail at the seam.
        for side in (-1,1):
            relief=cube('slide rail clearance',(63.0,side*12.15,0.31),(35.0,0.8,0.72))
            apply_boolean(obj,relief,'DIFFERENCE')
        engraved_star(obj)
    import bmesh
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=0.00001)
    bmesh.ops.dissolve_limit(bm, angle_limit=0.00001, verts=list(bm.verts), edges=list(bm.edges), use_dissolve_boundaries=False)
    bmesh.ops.triangulate(bm, faces=list(bm.faces), quad_method='BEAUTY', ngon_method='BEAUTY')
    bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=0.00001)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free();obj.data.update()
    return obj

def wand():
    # Circular taper with a printable flat on its lower side.
    bpy.ops.mesh.primitive_cone_add(vertices=96, radius1=SHAFT_TIP_DIAMETER/2,
      radius2=8.0, depth=SHAFT_LENGTH,
      location=(-SHAFT_LENGTH/2,0,0), rotation=(0,math.pi/2,0))
    obj=bpy.context.object;obj.name='wand_shaft'
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    peg=cylinder('peg',((PEG_LENGTH-.5)/2,0,0),PEG_DIAMETER/2,PEG_LENGTH+.5,'X')
    apply_boolean(obj,peg,'UNION')
    # Flat touches plate along the whole part, still leaves >= 4.8 mm at the tip.
    lower=cube('flat cut',(-100,0,-12.2),(250,30,20))
    apply_boolean(obj,lower,'DIFFERENCE')
    flange=cylinder('retention collar',(10,0,0),7.5,2.0,'X')
    apply_boolean(obj,flange,'UNION')
    # Extend the same build-plate flat across the captive collar as well.
    lower=cube('collar flat',(-100,0,-12.2),(250,30,20))
    apply_boolean(obj,lower,'DIFFERENCE')
    return obj


def make_slide():
    # A windowed frame clears the middle of the PCB. Its two edge feet
    # contact only the outermost 0.8 mm of a nominal 18 mm wide board.
    obj = cube('imu_slide_cover',(60,0,-1.225),(12,22.5,1.35))
    window=cube('cover window',(60,0,-1.225),(8.0,16.0,3.0))
    apply_boolean(obj,window,'DIFFERENCE')
    for side in (-1,1):
        pad=cube('pcb edge pad',(60,side*8.70,-3.90),(12,0.8,4.05))
        apply_boolean(obj,pad,'UNION')
    import bmesh
    bm=bmesh.new();bm.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=0.00001)
    bmesh.ops.triangulate(bm,faces=list(bm.faces))
    bmesh.ops.dissolve_degenerate(bm,edges=list(bm.edges),dist=0.00001)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(obj.data);bm.free();obj.data.update()
    return obj

top=shell(True)
bottom=shell(False)
shaft=wand()
cover=make_slide()

# Keep the assembly view in a source .blend. Components remain individually editable meshes.
bpy.ops.wm.save_as_mainfile(filepath=str(OUTPUT/'wand_slide_assembly.blend'))

# STL meshes: put each exterior surface on z=0. Handles sit cavity-up.
for obj in (top,bottom,shaft,cover):
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active=obj
    print_obj=obj.copy()
    print_obj.data=obj.data.copy()
    bpy.context.collection.objects.link(print_obj)
    obj.select_set(False); print_obj.select_set(True)
    bpy.context.view_layer.objects.active=print_obj
    if obj in (top,bottom):
        # Stand each half on its front circular end.
        print_obj.rotation_euler.y=-math.pi/2
    elif obj is cover:
        # Print the frame's broad flat roof on the plate, feet upward.
        print_obj.rotation_euler.x=math.pi
    bpy.ops.object.transform_apply(location=False,rotation=True,scale=False)
    bpy.context.view_layer.update()
    min_z=min((print_obj.matrix_world@Vector(corner)).z for corner in print_obj.bound_box)
    print_obj.location.z-=min_z
    bpy.ops.wm.stl_export(filepath=str(OUTPUT/(obj.name+'.stl')),export_selected_objects=True)
    print('EXPORTED',obj.name,tuple(round(x,2) for x in print_obj.dimensions), 'bed_z',min_z)
    bpy.data.objects.remove(print_obj,do_unlink=True)
