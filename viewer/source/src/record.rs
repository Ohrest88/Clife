//! Keeps the pictures that the page shows and turns them into a GIF or an MP4, without other programs.
use flate2::{Compression, read::ZlibDecoder, write::ZlibEncoder};
use gif::{Encoder, Frame, Repeat};
use std::{
    collections::HashMap,
    io::{Read, Write},
    sync::{Arc, Mutex},
};

/// Compressed pictures may take this much memory together.
const FULL: usize = 2 << 30;
const LARGEST: usize = 3840;

#[derive(Default)]
struct Film {
    w: usize,
    h: usize,
    /// Pictures as compressed RGB. A picture that did not change is the same one again.
    pictures: Vec<Arc<Vec<u8>>>,
    bytes: usize,
    /// How many of the pictures are in a file that was made.
    saved: usize,
}

#[derive(Default)]
pub struct Recorder(Mutex<Film>);

type Result<T> = std::result::Result<T, String>;

impl Recorder {
    /// "pictures width height"
    pub fn state(&self) -> Vec<u8> {
        let f = self.0.lock().unwrap();
        format!("{} {} {}", f.pictures.len(), f.w, f.h).into_bytes()
    }

    /// Answers the page's "film-..." requests.
    pub fn run(&self, what: &str, q: &HashMap<String, String>, body: &[u8]) -> Result<Vec<u8>> {
        let num = |k: &str| q.get(k).and_then(|v| v.parse::<usize>().ok()).unwrap_or(0);
        match what {
            "state" => {}
            "add" => self.add(num("w"), num("h"), body)?,
            "discard" => self.discard(),
            #[cfg(target_arch = "wasm32")]
            "picture" => return self.picture(num("i")),
            #[cfg(target_arch = "wasm32")]
            "video" => return self.video(num("fps") as u32, body),
            "gif" | "mp4" => return self.save(what, num("fps") as u32),
            _ => return Err("Unknown request".into()),
        }
        Ok(self.state())
    }

    /// Are there pictures that are in no file yet?
    #[cfg(not(target_arch = "wasm32"))]
    pub fn unsaved(&self) -> bool {
        let f = self.0.lock().unwrap();
        f.pictures.len() > f.saved
    }

    pub fn discard(&self) {
        *self.0.lock().unwrap() = Film::default();
    }

    /// Adds a picture of w x h pixels, 4 bytes each (the last is ignored).
    pub fn add(&self, w: usize, h: usize, rgba: &[u8]) -> Result<()> {
        let ok = |v: usize| (16..=LARGEST).contains(&v) && v.is_multiple_of(2);
        if !ok(w) || !ok(h) || rgba.len() != w * h * 4 {
            return Err("Bad picture".into());
        }
        let rgb: Vec<u8> = rgba.chunks_exact(4).flat_map(|p| [p[0], p[1], p[2]]).collect();
        let mut z = ZlibEncoder::new(Vec::new(), Compression::fast());
        z.write_all(&rgb).map_err(|e| e.to_string())?;
        let z = z.finish().map_err(|e| e.to_string())?;
        let mut f = self.0.lock().unwrap();
        if f.pictures.is_empty() {
            (f.w, f.h) = (w, h);
        } else if (f.w, f.h) != (w, h) {
            return Err("The picture size changed during the recording.".into());
        }
        if f.bytes + z.len() > FULL {
            return Err("The recording is full. Save it, then discard it to start a new one.".into());
        }
        let p = match f.pictures.last() {
            Some(last) if **last == z => last.clone(),
            _ => {
                f.bytes += z.len();
                Arc::new(z)
            }
        };
        f.pictures.push(p);
        Ok(())
    }

    /// The whole recording as "gif" or "mp4". New pictures can be added meanwhile.
    pub fn save(&self, kind: &str, fps: u32) -> Result<Vec<u8>> {
        if !(1..=50).contains(&fps) {
            return Err("Bad speed".into());
        }
        let (w, h, pictures) = {
            let f = self.0.lock().unwrap();
            (f.w, f.h, f.pictures.clone())
        };
        if pictures.is_empty() {
            return Err("Nothing has been recorded yet.".into());
        }
        let file = if kind == "gif" { gif(w, h, &pictures, fps) } else { mp4(w, h, &pictures, fps) }?;
        let mut f = self.0.lock().unwrap();
        f.saved = pictures.len().min(f.pictures.len());
        Ok(file)
    }
}

fn unpack(z: &[u8], size: usize) -> Result<Vec<u8>> {
    let mut rgb = Vec::with_capacity(size);
    ZlibDecoder::new(z).read_to_end(&mut rgb).map_err(|_| "a picture was lost")?;
    if rgb.len() == size { Ok(rgb) } else { Err("a picture was lost".into()) }
}

fn gif(w: usize, h: usize, pictures: &[Arc<Vec<u8>>], fps: u32) -> Result<Vec<u8>> {
    let bad = |e: gif::EncodingError| e.to_string();
    let mut out = Vec::new();
    let mut enc = Encoder::new(&mut out, w as u16, h as u16, &[]).map_err(bad)?;
    enc.set_repeat(Repeat::Infinite).map_err(bad)?;
    let mut last: Option<(&Arc<Vec<u8>>, Vec<u8>)> = None;
    for (i, z) in pictures.iter().enumerate() {
        // Hundredths of a second, spread so that the total stays right (3 pictures/s: 33, 33, 34).
        let delay = ((i as u32 + 1) * 100 / fps - i as u32 * 100 / fps) as u16;
        // Only the part that changed is stored; one pixel if nothing did.
        let (mut x0, mut y0, mut x1, mut y1) = (0, 0, w, h);
        let rgb = match &last {
            Some((same, _)) if Arc::ptr_eq(same, z) => None,
            _ => Some(unpack(z, w * h * 3)?),
        };
        if let (Some(new), Some((_, old))) = (&rgb, &last) {
            let differs = |&y: &usize| new[y * w * 3..(y + 1) * w * 3] != old[y * w * 3..(y + 1) * w * 3];
            y0 = (0..h).find(differs).unwrap_or(0);
            y1 = (y0..h).rfind(differs).map_or(y0, |y| y + 1);
            let column = |x: usize| (y0..y1).any(|y| (0..3).any(|c| new[(y * w + x) * 3 + c] != old[(y * w + x) * 3 + c]));
            x0 = (0..w).find(|&x| column(x)).unwrap_or(0);
            x1 = (x0..w).rfind(|&x| column(x)).map_or(x0, |x| x + 1);
        }
        if rgb.is_none() || x1 <= x0 || y1 <= y0 {
            (x0, y0, x1, y1) = (0, 0, 1, 1);
        }
        let from = rgb.as_ref().unwrap_or_else(|| &last.as_ref().unwrap().1);
        let part: Vec<u8> = (y0..y1).flat_map(|y| from[(y * w + x0) * 3..(y * w + x1) * 3].iter().copied()).collect();
        // Exact with up to 256 colours; more are reduced to the best 256 for this picture.
        let mut frame = Frame::from_rgb_speed((x1 - x0) as u16, (y1 - y0) as u16, &part, 10);
        (frame.left, frame.top, frame.delay) = (x0 as u16, y0 as u16, delay);
        frame.dispose = gif::DisposalMethod::Keep;
        enc.write_frame(&frame).map_err(bad)?;
        if let Some(rgb) = rgb {
            last = Some((z, rgb));
        }
    }
    drop(enc);
    Ok(out)
}

/// The pictures of a video, as H.264.
struct Track {
    w: usize,
    h: usize,
    data: Vec<u8>,
    sizes: Vec<u32>,
    keys: Vec<u32>,
    sps: Vec<u8>,
    pps: Vec<u8>,
}
impl Track {
    fn new(w: usize, h: usize) -> Self {
        Track { w, h, data: vec![], sizes: vec![], keys: vec![], sps: vec![], pps: vec![] }
    }

    /// Adds one encoded picture.
    fn add(&mut self, bits: &[u8]) -> Result<()> {
        let before = self.data.len();
        for nal in nals(bits) {
            match nal[0] & 31 {
                7 => self.sps = nal.to_vec(),
                8 => self.pps = nal.to_vec(),
                kind => {
                    if kind == 5 && self.keys.last() != Some(&(self.sizes.len() as u32 + 1)) {
                        self.keys.push(self.sizes.len() as u32 + 1);
                    }
                    self.data.extend((nal.len() as u32).to_be_bytes());
                    self.data.extend(nal);
                }
            }
        }
        if self.data.len() == before {
            return Err("Could not make the video: a picture was lost".into());
        }
        self.sizes.push((self.data.len() - before) as u32);
        Ok(())
    }

    fn file(&self, fps: u32) -> Result<Vec<u8>> {
        if self.sps.len() < 4 || self.pps.is_empty() {
            return Err("Could not make the video".into());
        }
        if self.data.len() > u32::MAX as usize - (1 << 24) {
            return Err("The video is too long. Save it as shorter parts.".into());
        }
        Ok(wrap(self.w as u32, self.h as u32, fps, &self.sps, &self.pps, &self.data, &self.sizes, &self.keys))
    }
}

#[cfg(target_arch = "wasm32")]
fn mp4(_: usize, _: usize, _: &[Arc<Vec<u8>>], _: u32) -> Result<Vec<u8>> {
    Err("The browser makes the video".into())
}
#[cfg(target_arch = "wasm32")]
impl Recorder {
    /// Picture `i` for the browser's video encoder, 4 bytes per pixel.
    pub fn picture(&self, i: usize) -> Result<Vec<u8>> {
        let (z, size) = {
            let f = self.0.lock().unwrap();
            (f.pictures.get(i).ok_or("There is no such picture")?.clone(), f.w * f.h * 3)
        };
        Ok(unpack(&z, size)?.chunks_exact(3).flat_map(|p| [p[0], p[1], p[2], 255]).collect())
    }

    /// Makes an MP4 out of what the encoder gave back: for each picture its length in 4 bytes, then H.264.
    pub fn video(&self, fps: u32, mut b: &[u8]) -> Result<Vec<u8>> {
        if !(1..=50).contains(&fps) {
            return Err("Bad speed".into());
        }
        let mut f = self.0.lock().unwrap();
        let mut t = Track::new(f.w, f.h);
        while let Some((n, rest)) = b.split_first_chunk::<4>() {
            let (one, rest) = rest.split_at_checked(u32::from_le_bytes(*n) as usize).ok_or("Bad video")?;
            t.add(one)?;
            b = rest;
        }
        let file = t.file(fps)?;
        f.saved = t.sizes.len().min(f.pictures.len());
        Ok(file)
    }
}

#[cfg(not(target_arch = "wasm32"))]
fn mp4(w: usize, h: usize, pictures: &[Arc<Vec<u8>>], fps: u32) -> Result<Vec<u8>> {
    use openh264::{
        OpenH264API,
        encoder::{BitRate, EncoderConfig, FrameRate, IntraFramePeriod, QpRange, RateControlMode, UsageType, VuiConfig},
        formats::{RgbSliceU8, YUVBuffer},
    };
    let bad = |e: openh264::Error| format!("Could not make the video: {e}");
    let config = EncoderConfig::new()
        .usage_type(UsageType::ScreenContentRealTime)
        .rate_control_mode(RateControlMode::Off)
        .qp(QpRange::new(16, 24))
        .bitrate(BitRate::from_bps(20_000_000))
        .max_frame_rate(FrameRate::from_hz(fps as f32))
        .skip_frames(false)
        .intra_frame_period(IntraFramePeriod::from_num_frames(60))
        .vui(VuiConfig::bt601());
    let mut enc = openh264::encoder::Encoder::with_api_config(OpenH264API::from_source(), config).map_err(bad)?;
    let mut track = Track::new(w, h);
    for z in pictures {
        let rgb = unpack(z, w * h * 3)?;
        let yuv = YUVBuffer::from_rgb_source(RgbSliceU8::new(&rgb, (w, h)));
        track.add(&enc.encode(&yuv).map_err(bad)?.to_vec())?;
    }
    track.file(fps)
}

/// Splits H.264 with start codes (00 00 01) into its units.
fn nals(b: &[u8]) -> Vec<&[u8]> {
    let mut starts: Vec<usize> = (0..b.len().saturating_sub(3)).filter(|&i| b[i..i + 3] == [0, 0, 1]).map(|i| i + 3).collect();
    starts.push(b.len() + 3);
    starts.windows(2).filter_map(|s| {
        let mut n = &b[s[0]..(s[1] - 3).max(s[0])];
        while let [rest @ .., 0] = n {
            n = rest;
        }
        (!n.is_empty()).then_some(n)
    }).collect()
}

fn cell(name: &[u8; 4], parts: &[&[u8]]) -> Vec<u8> {
    let size = 8 + parts.iter().map(|p| p.len()).sum::<usize>();
    let mut b = Vec::with_capacity(size);
    b.extend((size as u32).to_be_bytes());
    b.extend(name);
    parts.iter().for_each(|p| b.extend(*p));
    b
}
fn words(v: &[u32]) -> Vec<u8> {
    v.iter().flat_map(|n| n.to_be_bytes()).collect()
}

/// An MP4 file around one H.264 track, with the index before the pictures.
#[allow(clippy::too_many_arguments)]
fn wrap(w: u32, h: u32, fps: u32, sps: &[u8], pps: &[u8], data: &[u8], sizes: &[u32], keys: &[u32]) -> Vec<u8> {
    let n = sizes.len() as u32;
    const TICKS: u32 = 1000;
    // Every speed on offer divides 1000 except by a rounding of less than a millisecond.
    let each = TICKS / fps;
    let long = n * each;
    let unit = [0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x4000_0000];
    let ftyp = cell(b"ftyp", &[b"isom", &words(&[512]), b"isomiso2avc1mp41"]);
    let mvhd = cell(b"mvhd", &[&words(&[0, 0, 0, TICKS, long, 0x10000, 0x0100_0000, 0, 0]), &words(&unit), &words(&[0, 0, 0, 0, 0, 0, 2])]);
    let tkhd = cell(b"tkhd", &[&words(&[3, 0, 0, 1, 0, long, 0, 0, 0, 0]), &words(&unit), &words(&[w << 16, h << 16])]);
    let mdhd = cell(b"mdhd", &[&words(&[0, 0, 0, TICKS, long, 0x55C4_0000])]);
    let hdlr = cell(b"hdlr", &[&words(&[0, 0]), b"vide", &words(&[0, 0, 0]), b"Video\0"]);
    let dinf = cell(b"dinf", &[&cell(b"dref", &[&words(&[0, 1]), &cell(b"url ", &[&words(&[1])])])]);
    let avcc = cell(b"avcC", &[&[1, sps[1], sps[2], sps[3], 0xFF, 0xE1], &(sps.len() as u16).to_be_bytes(), sps, &[1], &(pps.len() as u16).to_be_bytes(), pps]);
    let size = [(w as u16).to_be_bytes(), (h as u16).to_be_bytes()].concat();
    let avc1 = cell(b"avc1", &[&words(&[0, 1, 0, 0, 0, 0]), &size, &words(&[0x48_0000, 0x48_0000, 0]), &[0, 1], &[0; 32], &[0, 24, 0xFF, 0xFF], &avcc]);
    let table = |at: u32| {
        cell(b"stbl", &[
            &cell(b"stsd", &[&words(&[0, 1]), &avc1]),
            &cell(b"stts", &[&words(&[0, 1, n, each])]),
            &cell(b"stss", &[&words(&[0, keys.len() as u32]), &words(keys)]),
            &cell(b"stsc", &[&words(&[0, 1, 1, n, 1])]),
            &cell(b"stsz", &[&words(&[0, 0, n]), &words(sizes)]),
            &cell(b"stco", &[&words(&[0, 1, at])]),
        ])
    };
    let moov = |at: u32| {
        let minf = cell(b"minf", &[&cell(b"vmhd", &[&words(&[1, 0, 0])]), &dinf, &table(at)]);
        let trak = cell(b"trak", &[&tkhd, &cell(b"mdia", &[&mdhd, &hdlr, &minf])]);
        cell(b"moov", &[&mvhd, &trak])
    };
    let at = (ftyp.len() + moov(0).len() + 8) as u32;
    [ftyp, moov(at), cell(b"mdat", &[data])].concat()
}
