// Optional native helper. The Python CLI owns output paths and atomic writes.
mod mesh;
use std::{env, fs, time::Instant};

fn run() -> Result<(), String> {
    let args: Vec<_> = env::args_os().collect();
    if args.len() != 4 {
        return Err("expected target, input and staging path".into());
    }
    let mode = args[1].to_str().ok_or("invalid target")?;
    if fs::metadata(&args[2]).map_err(|e| e.to_string())?.len() > (mesh::MAX + 28) as u64 {
        return Err("input exceeds mesh limit".into());
    }
    let src = fs::read(&args[2]).map_err(|e| e.to_string())?;
    let t = Instant::now();
    if mode == "unpack" {
        let decoded = mesh::decode(&src)?;
        let micros = t.elapsed().as_micros();
        fs::write(&args[3], &decoded).map_err(|e| e.to_string())?;
        println!(
            r#"{{"asset_bytes":{},"geometry_bytes":{},"decode_us":{}}}"#,
            src.len(),
            decoded.len(),
            micros
        );
        return Ok(());
    }
    let codec = match mode {
        "zlib" | "analyze" => mesh::ZLIB,
        "lz4" => mesh::LZ4,
        _ => return Err("unknown target".into()),
    };
    let (asset, s) = mesh::compile(&src, codec)?;
    let micros = t.elapsed().as_micros();
    if mesh::decode(&asset)? != src {
        return Err("round trip differs".into());
    }
    if mode != "analyze" {
        fs::write(&args[3], &asset).map_err(|e| e.to_string())?;
    }
    println!(
        r#"{{"groups":{},"vertices":{},"triangles":{},"geometry_bytes":{},"asset_bytes":{},"compile_us":{},"constant_lanes":{},"shared_lanes":{},"octet_lanes":{},"literal_lanes":{},"verified":true}}"#,
        s.groups,
        s.vertices,
        s.triangles,
        src.len(),
        asset.len(),
        micros,
        s.constants,
        s.copies,
        s.octets,
        s.literals
    );
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        std::process::exit(2);
    }
}
