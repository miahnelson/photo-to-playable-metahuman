"""Generate a fitted high ponytail or low, loosely twisted bun as a static Alembic groom."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from scripts.ue.mhp_common import NAME_RE


def load_head(path):
    """Read UE's native skeletal glTF export in centimeters (+Y toward the face)."""
    with path.open("rb") as f:
        magic, version, _, size, kind = struct.unpack("<4sIIII", f.read(20))
        if magic != b"glTF" or version != 2 or kind != 0x4e4f534a:
            raise ValueError("Expected a binary glTF 2 UE head export")
        gltf = json.loads(f.read(size))
        _, kind = struct.unpack("<II", f.read(8))
        binary = f.read()
    nodes = gltf["nodes"]
    parents = {child: i for i, node in enumerate(nodes) for child in node.get("children", [])}

    def transform(index):
        node = nodes[index]
        if "matrix" in node:
            m = np.array(node["matrix"]).reshape(4, 4).T
        else:
            m = np.eye(4)
            m[:3, :3] = Rotation.from_quat(node.get("rotation", [0,0,0,1])).as_matrix()*node.get("scale", [1,1,1])
            m[:3, 3] = node.get("translation", [0,0,0])
        return transform(parents[index])@m if index in parents else m

    heads = [i for i, n in enumerate(nodes) if n.get("name") == "head"]
    if not heads:
        raise ValueError("The skinned head GLB must include the head joint")
    order = [0, 2, 1, 3]
    joint = transform(heads[0])[order][:, order]
    origin = joint[:3, 3]*100
    vertices = []
    for i, node in enumerate(nodes):
        if "mesh" not in node or "skin" not in node:
            continue
        m = transform(i)
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            acc = gltf["accessors"][primitive["attributes"]["POSITION"]]
            view = gltf["bufferViews"][acc["bufferView"]]
            if acc["componentType"] != 5126 or acc["type"] != "VEC3" or view["buffer"] != 0:
                raise ValueError("Expected an uncompressed UE GLB with float positions")
            offset = view.get("byteOffset",0)+acc.get("byteOffset",0)
            v = np.ndarray((acc["count"], 3), dtype="<f4", buffer=binary, offset=offset,
                           strides=(view.get("byteStride",12), 4))
            vertices.append((v@m[:3,:3].T + m[:3,3])[:,[0,2,1]]*100)
    if not vertices:
        raise ValueError("No skinned head found in the GLB")
    return np.vstack(vertices), origin, joint[:3,:3]


def unit(v):
    return v/np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6)


def low_bun(center, k, gather, bundle, add):
    """Fold locks into one low knot with loose ends, face-framing strands and nape wisps."""
    # Each loop starts and ends under the same twist. Different winding lengths,
    # depths and phases fill the center and break up the outer contour.
    for count, strands, size, diameter in (
            (120, 58, (1.3, 3.9), .013),
            (92, 52, (3.5, 4.9), .012),
            (120, 4, (4.6, 5.7), .005)):
        rand, t = bundle(count, strands, 62)
        phase = rand(0, 2*np.pi, .035)
        envelope = np.sin(np.pi*t)**.65
        angle = phase + rand(3.4, 7.3, .05)*t + .3*envelope*np.sin(9*t+phase)
        radius = rand(*size, .11)*envelope*(1+.1*np.sin(2*angle+phase)) + rand(.16, .68, .04)
        x = .95*radius*np.cos(angle) + .25*np.sin(phase)
        # Seat inner wraps against the nape. Outer locks loop over them at
        # different depths, avoiding a flat disk suspended behind the head.
        y = -rand(.65, 5.55, .09)*envelope + .94*envelope*np.sin(3*angle+phase)
        z = 1.04*radius*np.sin(angle) - .72*envelope + .25*np.cos(phase)
        add(center+k*(gather+np.stack((x,y,z),axis=-1)), diameter)

    # Loose tips curl away from the lower half of the knot and hang at the nape.
    rand, t = bundle(60, 5, 43)
    phase = rand(0, 2*np.pi, .09)
    wave = rand(5, 12, .12)*t+phase
    x = rand(-3.6, 3.6, .09)+rand(.42, 1.55, .08)*np.sin(wave)
    y = -2.6+rand(.8, 4.8, .08)*t + 1.3*np.cos(wave)
    z = rand(-1.8, 1.6, .1) - rand(7.4, 13., .23)*t + .63*np.sin(7*t+phase)
    add(center+k*(gather+np.stack((x,y,z),axis=-1)), .006)

    # Separate damp locks break up the center part. They clear the eyes and
    # taper down either side of the cheeks. The thinner set starts by the ears.
    for near_ear, count, strands, diameter in ((False, 28, 18, .011), (True, 46, 6, .007)):
        rand, t = bundle(count, strands, 47)
        n = len(rand(0, 1))
        sign = np.where(np.arange(n)[:,None]//strands%2, 1., -1.)
        phase = rand(0, 2*np.pi, .07)
        wave = rand(5., 10., .07)*t+phase
        if near_ear:
            x = rand(6.75, 7.55, .045)-rand(-.42, 2.4, .08)*t
            y = rand(1.15, 4.5, .085)-rand(.3, 4.1, .06)*t
            z = rand(1.8, 3.9, .09)-rand(9, 23, .36)*t
        else:
            x0 = rand(.5, 3.3, .055)
            x = x0+(rand(5.0, 7.1, .045)-x0)*(1-np.exp(-5*t))+rand(-.8, 1.15, .04)*t
            y = 8.65-rand(2.5, 4.2, .07)*t+1.37*np.sin(4.7*t)-.08*x0
            z = 5.7+.65*np.sin(6*t)-rand(12., 25., .36)*t
        x = sign*(x+rand(.24, .86, .055)*np.sin(wave))
        y = y+.47*np.cos(wave) + .27*np.sin(12*t+phase)
        add(center+k*np.stack((x,y,z),axis=-1), diameter)


def groom(vertices, seed=19, density=1., length=40., sweep=6.5, preset="ponytail"):
    """Generate fitted scalp sweeps, loose curls, falling locks and a folded band."""
    if preset not in ("ponytail", "bun"):
        raise ValueError("Expected a ponytail or bun preset")
    bun = preset == "bun"
    rng = np.random.default_rng(seed)
    top = vertices[:, 2].max()
    ring = vertices[(vertices[:,2] > top-9) & (vertices[:,2] < top-6)]
    if len(ring) < 80:
        raise ValueError("Insufficient scalp vertices")
    width = np.percentile(abs(ring[:,0]), 98)
    if not 5 < width < 10:
        raise ValueError("Expected an upright MetaHuman head in centimeters")
    k = width/7.5
    center = np.array([np.median(ring[:,0]), .5*(ring[:,1].min()+ring[:,1].max()), top-10*k])
    axes = k*np.array([7.5,9.55,10.])
    v = (vertices-center)/axes
    v = v[(v[:,2] > -.8) & (np.linalg.norm(v,axis=1) > .84)]
    tree = cKDTree(unit(v))
    radius = np.clip(np.linalg.norm(v,axis=1), .90, 1.13)
    gather = np.array([0.,-9.16,-2.2] if bun else [0.,-6.7,10.5])
    groups = []

    def add(points, diameter, taper=True):
        m, n, _ = points.shape
        t = np.linspace(0, 1, n)
        widths = diameter*rng.uniform(.74,1.24,(m,1))*(1-.92*t**3 if taper else np.ones(n))
        groups.append((points.astype("f"), (.5*widths).astype("f")))

    def bundle(groups, strands, steps):
        n = max(2, round(groups*density))
        def random(a,b,jitter=0.):
            value = rng.uniform(a,b,(n,1)).repeat(strands,axis=0)
            return value + rng.normal(0, jitter, value.shape)
        return random, np.linspace(0,1,steps)[None,:]

    # A smooth widow's peak, rounded temples and a short point above each ear.
    hairline = PchipInterpolator(
        [0,.22,.53,.74,.96,1.12,1.24,1.37,1.54,1.74,2.02,2.42,2.72,np.pi],
        [.43,.49,.46,.35,.17,.04,-.14,.01,.082,.031,-.34,-.56,-.65,-.69])

    def sweep_scalp(layer, count, clump, steps, diameter):
        rand, t = bundle(count, clump, steps)
        # Stratify roots independently of visible locks. Uniformly spaced roots
        # close the gaps that fully randomized clumps leave along the temples.
        n = max(2, round(count*density))*clump
        az = np.linspace(-np.pi,np.pi,n,endpoint=False)[:,None] + rng.normal(0,.006,(n,1))
        az *= np.where(abs(az)<1.2, .72+.28*abs(az)/1.2, 1.)
        a = abs(az)
        h = hairline(np.minimum(a,np.pi)) + .012*np.sin(15*az)+.008*np.sin(31*az+.7)
        if bun:
            # Sweep out from the part and down onto the temples.
            h += .062*np.exp(-(a/.26)**2) - .047*np.exp(-((a-.74)/.26)**2)
        h += rng.normal(0,.022,(n,1))
        if layer == "wisps":
            h -= rand(.015,.065,.008)
        start = np.stack((np.sin(az)*np.cos(h), np.cos(az)*np.cos(h), np.sin(h)),axis=-1)
        lift, part, progress = {
            "base": (.32, .19, .14), "locks": (1.52, .64, .81), "wisps": (1.92, .72, .08)
        }[layer]
        bend = np.stack((np.tanh(7*az)*(part+(.92-part)*np.sin(a)),
                         .68*np.cos(az), 1.12-.87*a/np.pi), axis=-1)
        s = rand(0,progress)**2
        u = s+(1-s)*t
        if layer == "wisps":
            u *= rand(.18,.71,.02)
        u = u[:,:,None]
        if bun:
            # Separate arcs over the crown and around the ears keep the low
            # gather behind the skull without clipping through the occiput.
            bend[:,:,0] *= 1.17
            lift = {"base": .55, "locks": .87, "wisps": 1.26}[layer]
            behind = np.stack((np.tanh(4*az)*(.15+.94*np.sin(a)),
                               -np.ones_like(az), .72*np.cos(a)+.18), axis=-1)
            base = unit((1-u)**3*start + 3*u*(1-u)**2*bend
                        + 3*u*u*(1-u)*behind + u**3*unit(gather))
        else:
            base = unit((1-u)**2*start + 2*u*(1-u)*bend + u*u*unit(gather))
        _, closest = tree.query(base,k=4)
        scalp = base*axes*np.mean(radius[closest],axis=-1,keepdims=True)
        # Give the front locks a soft arch and let individual fibers separate.
        envelope = np.sin(np.pi*t)**.65
        drift = np.sin(10*t+rand(0,6,.18)) * envelope
        height = lift*(rand(.45,1.1,.06)*envelope + .11*drift)
        height += .11-.21*np.exp(-t*75)
        if bun and layer != "wisps":
            # A shared crown profile keeps neighboring locks together. Vary
            # individual fibers instead of raising an entire bundle at once.
            envelope = np.sin(np.pi*u[:,:,0])**.76
            variation = rng.uniform(.64, 1.03, (n,1))
            crown = lift*variation*(1+.08*np.sin(7*az))*envelope + .06*drift
            height = .1-.22*np.exp(-t*75) + crown*np.minimum(1,t*10)
            if layer == "locks":
                height += .19*np.exp(-a*a)*np.sin(2*np.pi*np.minimum(t,.5))**2
        elif layer == "locks":
            height += .72*np.exp(-a*a)*np.sin(2*np.pi*np.minimum(t,.5))**2
        if bun and layer == "wisps":
            height *= rand(.53,1.05,.02)
            scalp[:,:,0] += k*.26*np.sin(11*t+rand(0,6,.08))*envelope
        scalp += base*height[:,:,None]*k
        scalp[:,:,0] += k*.15*lift*drift
        blend = np.clip((u-.82)/.18 if bun else (u-.64)/.36,0,1)
        blend = blend*blend*(3-2*blend)
        tie = gather+rng.normal(0,[.74,.36,.44],(n,1,3))
        add(center+(1-blend)*scalp + blend*tie*k, diameter)
        # A thinner root softens the silhouette instead of ending in blunt dots.
        groups[-1][1][:] *= .4+.6*np.minimum(1,t*13)

    if bun:
        sweep_scalp("base", 800, 16, 48, .014)
        sweep_scalp("locks", 420, 32, 51, .013)
        sweep_scalp("wisps", 375, 3, 31, .0055)
        low_bun(center, k, gather, bundle, add)
        return groups

    sweep_scalp("base", 800, 16, 34, .014)

    # Each lock shares a wave and sways independently toward the ends.
    rand, t = bundle(245, 64, 72)
    angle = rand(0,2*np.pi,.048)
    r = np.sqrt(rand(0,1))
    wave = rand(19,34,.10)*t + rand(0,2*np.pi,.12)
    curl = (.12 + 1.18*np.sqrt(t))*rand(.73,1.84,.12)
    volume = 1.25 + 7.85*np.sin(np.pi*t)**.62*(1.16-.44*t)
    # With the playable root's -90 degree yaw, negative rig X appears on the
    # viewer's left. Drift toward the wearer's right as the locks clear the tie.
    lateral = -sweep/k*(1-np.exp(-6*t*t))
    x = lateral+r*np.cos(angle)*volume + np.sin(wave)*curl + .55*np.sin(9*t)
    y = gather[1]-8.9*(1-(1-t)**5)+r*np.sin(angle)*volume*.69+np.cos(wave)*curl
    z = gather[2]+9.2*np.sin(3.1*np.minimum(1,t*2.3))*(1-t)**2
    z = z-length/k*t**1.2*rand(.73,1.06,.014)+r*np.sin(angle)*(2.-2*t)
    # Keep the tail behind the skull while allowing the lowest waves to fan out.
    y = np.minimum(y, -np.sqrt(np.maximum(0, 10.4**2-x*x-z*z))-.25)
    tail = np.stack((x,y,z),axis=-1)
    tail += rng.normal(0,.085,(len(x),1,3))+rng.normal(0,.034,tail.shape)
    add(center+k*tail,.014)

    # A pair of loose wave groups on each side of the face.
    rand, t = bundle(30, 19, 50)
    sign = np.where(np.arange(len(rand(-1,1)))[:,None]//19%2,1.,-1.)
    wave = rand(10,16,.08)*t+rand(-1,1,.16)
    x = sign*(rand(1.4,4.1,.16)*(1-t)**4+7.4*(1-(1-t)**4)+.83*np.sin(wave))
    y = rand(7.4,8.3,.15)-3.4*t+.92*np.cos(wave)+1.1*np.sin(np.pi*t)
    z = 5.5+1.35*np.sin(7*t)-rand(9,18,.23)*t
    add(center+k*np.stack((x,y,z),axis=-1), .008)

    rand, t = bundle(50, 15, 62)
    alpha = 2*np.pi*t+rand(0,.5,.03)
    phase = rand(0,2*np.pi,.05)
    r = 2.15+.55*np.cos(phase)+.22*np.sin(alpha*9)
    shift = .78*np.sin(phase)+.36*np.cos(alpha*9)
    loop = np.stack((r*np.cos(alpha),.77*r*np.sin(alpha)-.64*shift,.64*r*np.sin(alpha)+.77*shift),axis=-1)
    add(center+k*(gather+loop),.028,False)
    sweep_scalp("locks", 440, 32, 38, .014)
    sweep_scalp("wisps", 340, 3, 26, .0055)
    return groups


def preview(vertices, groups, path):
    """Diagnostic orthographic projections with approximate head depth occlusion."""
    import cv2
    panels = []
    # Keep the same scale in all three views, including long tails and sweeps.
    width, height = 500, 610
    bounds = np.array([np.vstack((p.min((0,1)),p.max((0,1)))) for p,_ in groups])
    side = max(abs(bounds[:,:,:2]).max(), abs(vertices[:,:2]).max())
    top = max(bounds[:,:,2].max(), vertices[:,2].max())
    low = min(bounds[:,:,2].min(), vertices[:,2].min())
    scale = min((width-22)/(2*side), (height-30)/(top-low))
    for yaw in (0, 90, 180):
        angle = np.radians(yaw)
        axes = np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1]])
        def project(points):
            u, depth, z = (points@axes.T).T
            return (width/2+u*scale).astype(int), depth, (15+(top-z)*scale).astype(int)
        background = np.full((height, width, 3), 126, dtype=np.uint8)
        zbuf = np.full(background.shape[:2], -500., np.float32)
        u, d, v = project(vertices)
        ok = (u>=0)&(u<width)&(v>=0)&(v<height)
        np.maximum.at(zbuf,(v[ok],u[ok]),d[ok])
        zbuf = cv2.dilate(zbuf, np.ones((9,9),np.uint8))
        background[zbuf>-100] = [140,165,186]
        for g,(points,_) in enumerate(groups):
            for i,strand in enumerate(points[::10]):
                u,d,v = project(strand)
                xy = np.column_stack([u,v]).astype(np.int32)
                visible = d+.2 > zbuf[v,u]
                slices = np.flatnonzero(np.diff(visible,prepend=False,append=False)).reshape(-1,2)
                color = tuple(int(x) for x in np.array([32,39,53])*(.70+(i%17)*.038))
                for l,r in slices:
                    cv2.polylines(background,[xy[l:r]],False,color,1,cv2.LINE_AA)
        panels.append(background)
    path.write_bytes(cv2.imencode(".png",np.hstack(panels))[1].tobytes())


def placement(origin, rotation, body_space):
    """Use UE's inverse reference bone transform for a body-space archive."""
    # The standard head basis is at the pitch singularity. Remove tiny export
    # errors before decomposing so they cannot turn into large roll/yaw values.
    pitch = -np.sign(rotation[2, 0])*90.
    if np.allclose(rotation, Rotation.from_euler("y", pitch, degrees=True).as_matrix(), atol=1e-4):
        rot = np.array([0.,pitch,0.])
    else:
        rot = Rotation.from_matrix(rotation.T).as_euler("xyz",degrees=True)*[-1,-1,1]
    center = np.zeros(3) if body_space else origin
    location = rotation.T @ (center - origin)
    return center, dict(loc=location.tolist(), rot=rot.tolist(), scale=1)


def generate(config, output, glb=None, seed=19, density=1., length=40., body_space=False, sweep=6.5,
             preset=None):
    cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    preset = preset or cfg.get("hair", {}).get("preset", "ponytail")
    if preset not in ("ponytail", "bun"):
        raise ValueError("Expected hair.preset to be ponytail or bun")
    if preset == "bun" and (length != 40. or sweep != 6.5):
        raise ValueError("The length and sweep controls apply to the ponytail preset")
    if not NAME_RE.fullmatch(cfg["name"]) or not .1 <= density <= 2 or not 25 <= length <= 55:
        raise ValueError("Provide a valid character name, density 0.1 to 2, and length 25 to 55 cm")
    if output.exists() or output.parent.resolve() != config.parent.resolve() or output.suffix.lower() != ".json":
        raise ValueError("Choose an unused .json next to the source config")
    if not -11 <= sweep <= 11:
        raise ValueError("Use --sweep from -11 to 11 cm")
    base = config.parent
    work = (base/cfg["paths"]["work_dir"]/cfg["name"]).resolve()
    vertices, origin, rotation = load_head(glb or work/"mh"/"char_head.glb")
    if not glb:
        lines = (work/"mh"/"head_ue.txt").read_text().splitlines()
        vertices = np.fromstring(lines[1],sep=" ").reshape(-1,3)
    groups = groom(vertices, seed, density, length, sweep, preset)
    folder = Path(tempfile.mkdtemp(prefix=preset+"_", dir=work))
    counts = np.concatenate([np.full(len(p),p.shape[1],dtype=np.int32) for p,r in groups])
    center, attach = placement(origin, rotation, body_space)
    pos = np.vstack([p.reshape(-1,3) for p,r in groups])-center
    radii = np.concatenate([r.ravel() for p,r in groups]).astype("f")
    abc = folder/(preset+".abc")
    print(f"{len(counts)} strands in {folder}",flush=True)
    preview(vertices, groups, folder/"projection.png")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        data = Path(tmp)/"curves.npz"
        np.savez(data, counts=counts, positions=pos.astype("f"), radii=radii)
        script = Path(__file__).parent/"scripts"/"blender"/"bl_ponytail.py"
        subprocess.run([str(base/cfg["paths"]["blender"]), "--background", "--factory-startup",
                        "--python-exit-code", "1", "--python", str(script.resolve()),
                        "--", str(data), str(abc)], check=True)
    if not abc.is_file() or abc.stat().st_size < len(pos)*10:
        raise ValueError("Alembic export missing or unexpectedly small")
    cfg.setdefault("hair",{}).update(abc=Path(os.path.relpath(abc,base)).as_posix(),variant="PT_"+folder.name[-8:],
                                      import_scale=[1,1,1], import_rotation=[0,0,0], xf=[*center.tolist(),0,1])
    if preset == "bun" or "preset" in cfg["hair"]:
        cfg["hair"]["preset"] = preset
    cfg.setdefault("play",{})["hair_attach"] = attach
    with output.open("x",encoding="utf-8") as f:
        json.dump(cfg,f,indent=2)
    return abc


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("config",type=Path)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--glb",type=Path,help="Exact fitted UE head GLB in bind pose")
    cli.add_argument("--preset", choices=["ponytail","bun"], help="Override hair.preset for this export")
    cli.add_argument("--seed",type=int,default=19)
    cli.add_argument("--density",type=float,default=1.)
    cli.add_argument("--length",type=float,default=40.)
    cli.add_argument("--sweep",type=float,default=6.5,help="Drift toward the wearer's right shoulder in cm")
    cli.add_argument("--body-space", action="store_true", help="Keep the rig origin for automatic inverse bind attachment")
    args = cli.parse_args()
    print(generate(**vars(args)))


if __name__ == "__main__":
    main()
