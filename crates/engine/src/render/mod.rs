//! Scene renderers. All three walk the same [`crate::scene::Scene`], so a figure
//! looks the same in every format.

mod flatten;

pub mod pdf;
pub(crate) mod png;
pub mod raster;
pub mod svg;
mod tiff;
mod webfont;

pub use flatten::flatten;
pub use png::add_text;
