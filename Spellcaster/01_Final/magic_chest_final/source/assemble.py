"""Run with Blender --background --python /path/to/assemble.py. Units: mm."""
from pathlib import Path
import math
import struct
import bpy
import bmesh
from mathutils import Vector, Euler, Matrix

root = Path(__file__).resolve().parent.parent
print_dir = root / "print"
print_dir.mkdir(exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 0.001
bpy.context.preferences.filepaths.save_version = 0
for module in ('base', 'lid'):
    path = root / 'source' / (module + '.py')
    exec(compile(path.read_text(), str(path), 'exec'), {'__name__': 'chest_part', '__file__': str(path)})

def hinge_pin():
    sections = [(-83.0, 3.6), (-80.9, 3.6), (-80.5, 2.0),
                (86.5, 2.0), (87.4, 1.55)]
    vertices, faces = [], []
    sides = 43
    for x, radius in sections:
        a = math.asin(-1.45 / radius)
        for j in range(sides):
            t = a + (math.pi - 2*a) * j / (sides-1)
            vertices.append((x, 74 + radius*math.cos(t), 56 + radius*math.sin(t)))
    faces.append(tuple(reversed(range(sides))))
    for i in range(len(sections)-1):
        for j in range(sides):
            k = (j+1)%sides
            faces.append((i*sides+j,i*sides+k,(i+1)*sides+k,(i+1)*sides+j))
    faces.append(tuple(range((len(sections)-1)*sides,len(vertices))))
    mesh = bpy.data.meshes.new('headed pin with FDM flat')
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    pin = bpy.data.objects.new('Pin_Axle',mesh)
    scene.collection.objects.link(pin)
    bpy.ops.mesh.primitive_cube_add(size=1,location=(83.5,74,56))
    slot = bpy.context.object
    slot.dimensions = (3.1,1.65,9)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    mod = pin.modifiers.new('tie keeper slot','BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.solver = 'EXACT'
    mod.object = slot
    bpy.context.view_layer.objects.active = pin
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(slot,do_unlink=True)
    return pin
hinge_pin()
bpy.context.view_layer.update()
parts = [o for o in scene.objects if o.type=='MESH' and o.name.startswith(('Base_', 'Lid_', 'Pin_'))]
assert {o.name for o in parts} == {'Base_Box', 'Pin_Axle', 'Lid_Pointer', 'Lid_Canopy', 'Lid_ServoTray'}
def export_part(obj, folder=print_dir):
    obj_eval = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = obj_eval.to_mesh()
    mesh.calc_loop_triangles()
    rotation = Euler(tuple(math.radians(v) for v in obj.get('print_rotation_deg', (0,0,0)))).to_matrix().to_4x4()
    transform = rotation @ obj_eval.matrix_world
    points = [transform @ v.co for v in mesh.vertices]
    mins = [min(p[i] for p in points) for i in range(3)]
    origin = Vector(mins)
    indices = [list(t.vertices) for t in mesh.loop_triangles]
    data = bytearray(80)
    data.extend(struct.pack('<I',len(indices)))
    for tri in indices:
        a,b,c = (points[i]-origin for i in tri)
        normal = (b-a).cross(c-a).normalized()
        data.extend(struct.pack('<12fH',*normal,*a,*b,*c,0))
    (folder / (obj.name + '.stl')).write_bytes(data)
    obj_eval.to_mesh_clear()
for obj in parts:
    export_part(obj)
scene.render.engine='BLENDER_WORKBENCH'
for area in bpy.context.screen.areas:
    if area.type=='VIEW_3D':
        space=area.spaces.active
        space.clip_end=3000
        space.region_3d.view_distance=350
        space.region_3d.view_location=(0,0,50)
        space.region_3d.view_rotation=Vector((-240,420,-200)).to_track_quat('-Z','Y')
bpy.ops.object.select_all(action='DESELECT')
bpy.ops.wm.save_as_mainfile(filepath=str(root/'model.blend'))
print('PRINT:', sorted(o.name for o in parts))

# Optional offcuts of the production surfaces allow hardware fit checks first.
fit_folder=root/'optional_fit'
fit_folder.mkdir(exist_ok=True)
def fit_coupon(target, name, center, dimensions, rotation):
    s=target.copy()
    s.data=target.data.copy()
    scene.collection.objects.link(s)
    s.name=name
    bpy.ops.mesh.primitive_cube_add(size=1,location=center)
    crop=bpy.context.object
    crop.dimensions=dimensions
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    op=s.modifiers.new('crop mounting face','BOOLEAN')
    op.operation='INTERSECT'
    op.solver='EXACT'
    op.object=crop
    bpy.context.view_layer.objects.active=s
    bpy.ops.object.modifier_apply(modifier=op.name)
    bpy.data.objects.remove(crop,do_unlink=True)
    assert len(s.data.vertices)>10
    s['print_rotation_deg']=list(rotation)
    export_part(s,fit_folder)
    bpy.data.objects.remove(s,do_unlink=True)
fit_coupon(bpy.data.objects['Lid_Canopy'],'Test_Servo', (5.37,0.17,78.02),(47.13,36.13,40.11),(180,0,0))
base=next(o for o in parts if o.name.startswith('Base_') and o.dimensions.x>190)
fit_coupon(base,'Test_LED',(0,-60.5,26.5),(40,21,41),(90,0,0))
# This crop retains all four pins and both tape pads so mounting can be
# tried against a real board before printing the full chest base.
fit_coupon(base,'Test_Pi_Dock',(-47,24.5,7.5),(78,78,15),(0,0,0))
