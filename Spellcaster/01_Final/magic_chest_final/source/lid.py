"""Treasure chest lid and SG90 pointer. World coordinates and STL units in mm."""
def make_chest_lid():
    import bpy, bmesh, math
    from mathutils import Vector

    def mesh_object(name, vertices, faces):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        return obj

    def loft(name, rings):
        n = len(rings[0])
        faces = [tuple(reversed(range(n)))]
        for i in range(len(rings)-1):
            for j in range(n):
                k = (j + 1) % n
                faces.append((n*i+j,n*i+k,n*(i+1)+k,n*(i+1)+j))
        end = n*(len(rings)-1)
        faces.append(tuple(end+j for j in range(n)))
        return mesh_object(name, [v for ring in rings for v in ring], faces)

    # Open-bottom arch. Two quarter ellipses blend into a flat servo mounting pad.
    def contour(inset=0.0, rim=0.0, bottom=56.0):
        side = 70 - inset + rim
        rise = 34 - inset
        arc = [(18+(side-18)*math.cos(i*math.pi/48),
                61+(rise+rim*math.cos(i*math.pi/48)**2)*math.sin(i*math.pi/48)) for i in range(25)]
        return [(-side,bottom)]+[(-y,z) for y,z in arc]+list(reversed(arc))+[(side,bottom)]

    def combine(obj, other, operation):
        mod = obj.modifiers.new('solid construction','BOOLEAN')
        mod.operation=operation
        mod.solver='EXACT'
        mod.object=other
        bpy.context.view_layer.objects.active=obj
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.data.objects.remove(other,do_unlink=True)

    def cube(x,y,z,sx,sy,sz):
        bpy.ops.mesh.primitive_cube_add(size=1,location=(x,y,z))
        obj=bpy.context.object
        obj.dimensions=(sx,sy,sz)
        bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
        return obj

    def cylinder(x,y,z,r,length,axis):
        bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=r,depth=length,
            location=(x,y,z),rotation=(0,math.pi/2,0) if axis=='X' else (0,0,0))
        return bpy.context.object

    def capsule_slot(obj,x,y,z,width,depth,angleLength):
        # rectangular slots fit ordinary narrow cable ties. Corners are FDM-radiused in practice.
        combine(obj,cube(x,y,z,width,depth,angleLength),'DIFFERENCE')

    # Solid end walls are retained when hollowing the continuous outside shell.
    # Ribs taper flush across the crown, forming a full-width first-layer landing.
    sections=[(-100,0),(-95.4,0),(-94.75,.65),(-92.15,.65),(-91.5,0),
              (-69,0),(-68,1.35),(-55,1.35),(-54,0),
              (54,0),(55,1.35),(68,1.35),(69,0),
              (89.6,0),(90.25,.65),(92.85,.65),(93.5,0),(100,0)]
    canopy=loft('Lid_Canopy',[[(x,y,z) for y,z in contour(0,rim)] for x,rim in sections])
    cavity=loft('hollow', [[(x,y,z) for y,z in contour(2.6,0,54)]
                           for x in (-97.4,97.4)])
    combine(canopy,cavity,'DIFFERENCE')

    # Symmetric shallow stars share the same ruled segment of the front arch.
    # Depth is limited to 0.48 mm; lines remain wide enough for a 0.4 mm nozzle.
    angle = math.acos((50.0-18.0)/52.0)
    tangent = Vector((0, 0.891, 0.454))
    normal = Vector((0,-0.454, 0.891))
    def engrave_star(x_center, width, height, waist):
        center = Vector((x_center,-50,61+34*math.sin(angle)))
        points = [(0,height),(waist,waist),(width,0),(waist,-waist),
                  (0,-height),(-waist,-waist),(-width,0),(-waist,waist)]
        vertices=[]
        for depth in (-0.48,2.0):
            for x,v in points:
                vertices.append(tuple(center+Vector((x,0,0))+tangent*v+normal*depth))
        n=len(points)
        faces=[tuple(reversed(range(n))),tuple(range(n,2*n))]
        faces.extend((j,(j+1)%n,(j+1)%n+n,j+n) for j in range(n))
        starcut=mesh_object('four point star engraving',vertices,faces)
        combine(canopy,starcut,'DIFFERENCE')
    for xx,w,h,neck in [(0,9,7,1.4),(-42,7,6,1.3),(42,7,6,1.3),
                         (-79,4.3,3.8,1.0),(79,4.3,3.8,1.0)]:
        engrave_star(xx,w,h,neck)
    # Slim accent lines run between stars along the ruled curve.
    def line(x1,x2):
        center=Vector(((x1+x2)/2,-50,61+34*math.sin(angle)))
        points=[(-(x2-x1)/2,-.55),((x2-x1)/2,-.55),
                ((x2-x1)/2,.55),(-(x2-x1)/2,.55)]
        vs=[tuple(center+Vector((x,0,0))+tangent*v+normal*d)
            for d in (-.48,2) for x,v in points]
        faces=[(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
        cut=mesh_object('constellation line',vs,faces)
        combine(canopy,cut,'DIFFERENCE')
    for a,b in [(-31,-12),(12,31)]:
        line(a,b)

    # Fine recessed plank seams follow several chords of the arched lid.
    # Stop each seam short of the raised bands so they remain visually continuous.
    for sign in (-1,1):
        for j in (4,9,17,22):
            a0=j*math.pi/48
            a1=(j+1)*math.pi/48
            p0=Vector((0,sign*(18+52*math.cos(a0)),61+34*math.sin(a0)))
            p1=Vector((0,sign*(18+52*math.cos(a1)),61+34*math.sin(a1)))
            center=(p0+p1)/2
            tangent=(p1-p0).normalized()
            normal=Vector((0,sign*abs(tangent.z),abs(tangent.y)))
            for x0,x1 in [(-90,-69),(-54,54),(69,90)]:
                middle=(x0+x1)/2
                pts=[(-(x1-x0)/2,-.62),((x1-x0)/2,-.62),
                     ((x1-x0)/2,.62),(-(x1-x0)/2,.62)]
                vs=[tuple(center+Vector((middle+x,0,0))+tangent*v+normal*d)
                    for d in (-.5,1.5) for x,v in pts]
                fs=[(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
                tool=mesh_object('arched plank groove',vs,fs)
                combine(canopy,tool,'DIFFERENCE')

    # Body top/gearbox enters the generously sized opening from below; mounting ears
    # seat against the roof underside and a narrow cable tie clamps each ear.
    capsule_slot(canopy,5.5,0,94,25.2,14.3,12)
    for x in (-10.3,21.3):
        for y in (-8.2,8.2):
            capsule_slot(canopy,x,y,94,3.6,2.3,12)

    # Open servo cradle: backing wall and two rails for a separate bottom
    # slide. Fully open at +Y. The body is inserted from below and held
    # against the lid while the lower slide is installed from the side.
    combine(canopy,cube(5.5,-8.0,77.25,26.0,2.6,30.7),'UNION')
    combine(canopy,cube(-6.35,0.35,63.75,2.3,19.3,5.5),'UNION')
    combine(canopy,cube(17.35,0.35,63.75,2.3,19.3,5.5),'UNION')
    combine(canopy,cube(-5.95,0.45,63.2,2.1,19.5,2.0),'DIFFERENCE')
    combine(canopy,cube(16.95,0.45,63.2,2.1,19.5,2.0),'DIFFERENCE')
    # Thin 0.2-mm boolean overlap avoids coincident faces during union.
    # The end tab is accessible for transparent tape on the chassis.
    servo_slide=cube(5.5,4.25,63.2,24.6,21.5,1.6)
    servo_slide.name='Lid_ServoTray'
    servo_slide['print_rotation_deg']=[0,0,0]

    # Clearance for the two stationary knuckles at all lid angles.
    for x in (-64,64):
        combine(canopy,cylinder(x,74,56,5.25,33.4,'X'),'DIFFERENCE')

    for x in (-32,32):
        barrel=cylinder(x,74,56,4.6,22,'X')
        bracket=cube(x,71.1,58.1,22,7.2,4.0)
        combine(canopy,bracket,'UNION')
        combine(canopy,barrel,'UNION')
        combine(canopy,cylinder(x,74,56,2.3,23.5,'X'),'DIFFERENCE')

    # One-piece pointer, rounded counterweight, broad tapered star and an integral
    # saddle to support the stock single arm. Center screw remains accessible.
    def disc(x,y,r):
        return cylinder(x,y,107.3,r,2.6,'Z')

    pointer=cube(7.5,0,107.3,79,5,2.6)
    pointer.name='Lid_Pointer'
    combine(pointer,disc(-32,0,4.5),'UNION')
    combine(pointer,disc(0,0,5.8),'UNION')
    saddle = cube(9.5,0,107.3,17.8,12.4,2.6)
    combine(pointer,saddle,'UNION')
    # Polygonal, blunted star (tip is truncated, avoiding narrow needles).
    star=[]
    for j in range(10):
        t=j*math.pi/5
        if j%2:
            star.append((47+6.50*math.cos(t),6.50*math.sin(t)))
        else:
            for dt in (-.055,.055):
                star.append((47+11.0*math.cos(t+dt),11.0*math.sin(t+dt)))
    st=loft('star',[[(x,y,z) for x,y in star] for z in (106,108.6)])
    combine(pointer,st,'UNION')
    combine(pointer,cylinder(0,0,107.3,2.65,4,'Z'),'DIFFERENCE')
    for x in (7.1,14.4):
        for y in (-4.15,4.15):
            capsule_slot(pointer,x,y,107.3,2.95,1.65,5)
    for obj,rot in [(canopy,(180,0,0)),(pointer,(0,0,0)),(servo_slide,(0,0,0))]:
        obj['print_rotation_deg'] = list(rot)
        # Normalize part coordinates to world space. Keep the original names.
        mesh=obj.data
        mesh.transform(obj.matrix_world)
        from mathutils import Matrix
        obj.matrix_world=Matrix.Identity(4)
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=.0001)
        bmesh.ops.dissolve_limit(bm,angle_limit=.00015,verts=list(bm.verts),edges=list(bm.edges))
        bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=0.0001)
        bmesh.ops.triangulate(bm,faces=list(bm.faces),ngon_method='BEAUTY')
        bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=0.0001)
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
    return canopy,pointer

make_chest_lid()
