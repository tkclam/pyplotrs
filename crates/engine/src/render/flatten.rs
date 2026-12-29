//! Turns the groups that are to be pixels in vector formats into images.

use std::borrow::Cow;

use kurbo::{Affine, Rect};

use super::raster::render_pixmap;
use crate::scene::{Group, ImageData, ImageNode, Node, Scene};

/// `scene` with every [`Group::raster`] group as an image at `dpi`.
pub fn flatten(scene: &Scene, dpi: f64) -> Result<Cow<'_, Scene>, String> {
    if !any(&scene.nodes) {
        return Ok(Cow::Borrowed(scene));
    }
    let nodes = walk(&scene.nodes, Affine::IDENTITY, scene, dpi / 72.0)?;
    Ok(Cow::Owned(Scene {
        size: scene.size,
        nodes,
    }))
}

fn any(nodes: &[Node]) -> bool {
    nodes
        .iter()
        .any(|n| matches!(n, Node::Group(g) if g.raster || any(&g.children)))
}

fn walk(nodes: &[Node], to_page: Affine, scene: &Scene, scale: f64) -> Result<Vec<Node>, String> {
    let mut out = Vec::with_capacity(nodes.len());
    for node in nodes {
        match node {
            Node::Group(g) if g.raster => {
                // The image goes where the group was, with its name.
                let children = image(g, to_page, scene, scale)?.into_iter().collect();
                out.push(Node::Group(Group {
                    name: g.name.clone(),
                    transform: to_page.inverse(),
                    children,
                    ..Group::default()
                }));
            }
            Node::Group(g) => out.push(Node::Group(Group {
                name: g.name.clone(),
                transform: g.transform,
                clip: g.clip.clone(),
                opacity: g.opacity,
                raster: false,
                children: walk(&g.children, to_page * g.transform, scene, scale)?,
            })),
            _ => out.push(node.clone()),
        }
    }
    Ok(out)
}

/// The pixels of a group, placed on the page; `None` if it has none.
fn image(
    group: &Group,
    to_page: Affine,
    scene: &Scene,
    scale: f64,
) -> Result<Option<Node>, String> {
    let alone = Scene {
        size: scene.size,
        nodes: vec![Node::Group(Group {
            transform: to_page,
            children: vec![Node::Group(group.clone())],
            ..Group::default()
        })],
    };
    let pixmap = render_pixmap(&alone, scale, true)?;
    let (width, height) = (pixmap.width() as usize, pixmap.height() as usize);
    let data = pixmap.take_demultiplied();
    let inked = |row: usize| {
        let row = data[row * width * 4..(row + 1) * width * 4]
            .as_chunks::<4>()
            .0;
        let first = row.iter().position(|p| p[3] > 0)?;
        let last = row.iter().rposition(|p| p[3] > 0)?;
        Some((first, last + 1))
    };
    let (mut rows, mut columns) = (None, (width, 0));
    for row in 0..height {
        if let Some((from, to)) = inked(row) {
            rows = Some((rows.map_or(row, |(first, _)| first), row + 1));
            columns = (columns.0.min(from), columns.1.max(to));
        }
    }
    let Some((top, bottom)) = rows else {
        return Ok(None);
    };
    let (left, right) = columns;
    let mut cut = Vec::with_capacity((bottom - top) * (right - left) * 4);
    for row in top..bottom {
        cut.extend_from_slice(&data[(row * width + left) * 4..(row * width + right) * 4]);
    }
    let place = Rect::new(
        left as f64 / scale,
        top as f64 / scale,
        right as f64 / scale,
        bottom as f64 / scale,
    );
    let data = ImageData::from_rgba8(cut, (right - left) as u32, (bottom - top) as u32);
    Ok(Some(Node::Image(ImageNode::new(data, place))))
}
