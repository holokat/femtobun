use std::env;
use std::hint::black_box;
use std::time::Instant;

#[inline(never)]
fn bench_kernel(n: u64) -> u64 {
    let mut acc = 0_u64;
    for value in 0..n {
        if value & 1 == 0 {
            acc = acc.wrapping_add(value.wrapping_mul(value));
        }
    }
    acc
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: {} N REPS", args[0]);
        std::process::exit(2);
    }
    let n: u64 = args[1].parse().expect("invalid N");
    let reps: u64 = args[2].parse().expect("invalid REPS");
    if reps == 0 || n > 4_294_967_280 {
        eprintln!("N or REPS is outside the benchmark contract");
        std::process::exit(2);
    }

    let kernel_result = bench_kernel(black_box(n));
    let warmup = bench_kernel(black_box(n + 1));
    let mut checksum = 0x6a09e667f3bcc909_u64 ^ warmup;
    let start = Instant::now();
    for rep in 0..reps {
        let value = bench_kernel(black_box(n + (rep & 15)));
        checksum = (checksum ^ value)
            .rotate_left(17)
            .wrapping_add(0x9e3779b97f4a7c15);
    }
    let elapsed_ns = start.elapsed().as_nanos();
    println!(
        "{{\"n\":{n},\"reps\":{reps},\"kernel_result\":{kernel_result},\"checksum\":{checksum},\"elapsed_ns\":{elapsed_ns}}}"
    );
}
