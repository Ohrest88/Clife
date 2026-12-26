//! The squint view: every point shows the average of the cells around it, like looking at a
//! screen from far away. The same rule applies everywhere on the field.

/// Average of `px` (width `w`) over a box of `bx` x `by` pixels around each pixel, for the
/// part of the picture that is `pad` pixels away from its edge. Boxes may have fractional sizes.
pub fn blur(px: &[f32], w: usize, h: usize, bx: f64, by: f64, pad: [usize; 2]) -> Vec<f32> {
    // Running sums turn each average into two look-ups, whatever the size of the box.
    let line = |src: &mut dyn Iterator<Item = f64>, len: usize, size: f64, put: &mut dyn FnMut(usize, f64)| {
        let mut sum = Vec::with_capacity(len + 1);
        sum.push(0.);
        src.for_each(|v| sum.push(sum[sum.len() - 1] + v));
        let at = |t: f64| {
            let t = t.clamp(0., len as f64);
            let i = (t as usize).min(len - 1);
            sum[i] + (sum[i + 1] - sum[i]) * (t - i as f64)
        };
        for i in 0..len {
            let c = i as f64 + 0.5;
            put(i, (at(c + size / 2.) - at(c - size / 2.)) / size);
        }
    };
    let mut rows = vec![0f64; w * h];
    for y in 0..h {
        line(&mut px[y * w..(y + 1) * w].iter().map(|&v| f64::from(v)), w, bx, &mut |x, v| rows[y * w + x] = v);
    }
    let (iw, ih) = (w - 2 * pad[0], h - 2 * pad[1]);
    let mut out = vec![0f32; iw * ih];
    for x in 0..iw {
        line(&mut (0..h).map(|y| rows[y * w + x + pad[0]]), h, by, &mut |y, v| {
            if y >= pad[1] && y < h - pad[1] {
                out[(y - pad[1]) * iw + x] = v as f32;
            }
        });
    }
    out
}

/// The distance after which a line of sums repeats itself, in pixels, if it clearly does.
pub fn repeat(line: &[f64]) -> Option<f64> {
    let n = line.len();
    if n < 64 {
        return None;
    }
    // Smooth a little first: the distance is rarely a whole number of pixels, and sharp lines
    // would then only match every second or third time.
    let half = n / 600 + 1;
    let mut v = line.to_vec();
    for _ in 0..3 {
        v = (0..n).map(|i| {
            let part = &v[i.saturating_sub(half)..(i + half + 1).min(n)];
            part.iter().sum::<f64>() / part.len() as f64
        }).collect();
    }
    // How well the line matches itself after moving it by `lag`: 1 is a perfect match. Slow changes
    // are removed by comparing steps between neighbours instead of the values.
    let d: Vec<f64> = v.windows(2).map(|a| a[1] - a[0]).collect();
    let like = |lag: usize| {
        let (a, b) = (&d[..d.len() - lag], &d[lag..]);
        let dot = |a: &[f64], b: &[f64]| a.iter().zip(b).map(|(x, y)| x * y).sum::<f64>();
        dot(a, b) / (dot(a, a) * dot(b, b)).sqrt().max(1e-300)
    };
    let score: Vec<f64> = (0..n / 2).map(|l| if l < 8 { 0. } else { like(l) }).collect();
    let peak = |l: usize| l > 8 && l + 1 < score.len() && score[l] >= score[l - 1] && score[l] >= score[l + 1];
    let best = (9..n / 4).filter(|&l| peak(l)).map(|l| score[l]).fold(0., f64::max);
    if best < 0.25 {
        return None;
    }
    let mut p = (9..n / 4).find(|&l| peak(l) && score[l] > 0.8 * best)? as f64;
    // The match many repeats away tells the distance more exactly.
    for k in 2.. {
        let c = (p * k as f64).round() as usize;
        let slack = (p / 6.).ceil().min(3.) as usize;
        if c + slack + 1 >= score.len() {
            break;
        }
        let Some(l) = (c - slack..=c + slack).filter(|&l| peak(l)).max_by(|&a, &b| score[a].total_cmp(&score[b])) else { continue };
        if score[l] > 0.5 * best {
            p = l as f64 / k as f64;
        }
    }
    Some(p)
}

/// The darkest level that covers a good part of the lit area: what the field looks like when "off".
pub fn dark(px: &[f32]) -> f32 {
    let top = px.iter().copied().fold(0., f32::max);
    if top == 0. {
        return 0.;
    }
    const N: usize = 200;
    let mut bins = [0usize; N];
    for &v in px.iter().filter(|&&v| v > top * 0.1) {
        bins[((v / top * N as f32) as usize).min(N - 1)] += 1;
    }
    let total: usize = bins.iter().sum();
    let around = |i: usize| bins[i.saturating_sub(2)..(i + 3).min(N)].iter().sum::<usize>();
    let i = (0..N).find(|&i| around(i) * 20 > total && around(i) >= around((i + 1).min(N - 1))).unwrap_or(0);
    // Slightly above it, so that what little of the grid survives the blur stays black.
    (i as f32 + 3.) / N as f32 * top
}
