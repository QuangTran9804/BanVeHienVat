"""args: out_prefix percent f,t,s,b,iso
Each view gives two files from one render: <prefix><view>.png and <prefix><view>_l.png (its Freestyle lines)."""
import bpy, glob, os, sys
pre, pct, which = sys.argv[sys.argv.index("--") + 1:][:3]
sc = bpy.context.scene; r = sc.render; r.resolution_percentage = int(pct); r.use_freestyle = True; FR = dict(f=1, t=2, s=3, b=4, iso=5)
g = bpy.data.node_groups.new("line", "CompositorNodeTree"); g.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
rl = g.nodes.new("CompositorNodeRLayers"); g.links.new(rl.outputs["Image"], g.nodes.new("NodeGroupOutput").inputs[0])
fo = g.nodes.new("CompositorNodeOutputFile"); fo.directory = os.path.dirname(pre); fo.file_output_items.new("RGBA", "line"); fo.format.media_type = "IMAGE"
fo.format.file_format = "PNG"; fo.format.color_mode = "RGBA"; fo.format.color_depth = "8"; g.links.new(rl.outputs["Freestyle"], fo.inputs[0]); sc.compositing_node_group = g
for k in which.split(","):
    sc.frame_set(FR[k]); tag = f"tmpline_{os.path.basename(pre)}{k}_"; fo.file_name = tag
    r.filepath = f"{pre}{k}.png"; bpy.ops.render.render(write_still=True)
    hit = glob.glob(os.path.join(glob.escape(fo.directory), tag + "*.png"))
    if len(hit) != 1: raise RuntimeError(f"Freestyle {k}: {hit}")
    os.replace(hit[0], f"{pre}{k}_l.png"); print("DONE", k, flush=True)
