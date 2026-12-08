import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

struct MapMarker: Codable, Equatable, Sendable {
    let mapId: String
    let x: Double
    let y: Double
}

struct FestivalMap: Codable, Identifiable, Sendable {
    let id: String
    let festivalId: String
    let contentType: String
    // An invalid base64 string can leave the schedule readable without its map.
    let encodedImage: String

    init(id: String, festivalId: String, contentType: String, data: Data) {
        self.id = id
        self.festivalId = festivalId
        self.contentType = contentType
        self.encodedImage = data.base64EncodedString()
    }

    var data: Data? { Data(base64Encoded: encodedImage) }

    func decodedImage() -> CGImage? {
        guard let data, let image = try? MapImageUpload(data),
              image.contentType == contentType else { return nil }
        return image.image
    }
}

struct MapImageUpload: Sendable {
    let data: Data
    let contentType: String
    let image: CGImage

    init(_ data: Data) throws {
        let error = APIError(code: "map_image", message: "Choose a valid static JPEG or PNG map under 5 MB and up to 4096 × 4096 pixels.")
        guard data.count <= 5 * 1024 * 1024,
              let source = CGImageSourceCreateWithData(data as CFData, nil),
              CGImageSourceGetCount(source) == 1,
              let type = CGImageSourceGetType(source),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int,
              width > 0, height > 0, max(width, height) <= 4096 else { throw error }
        switch type as String {
        case UTType.jpeg.identifier: contentType = "image/jpeg"
        case UTType.png.identifier: contentType = "image/png"
        default: throw error
        }
        let options = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(width, height),
            kCGImageSourceShouldCacheImmediately: true
        ] as CFDictionary
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options),
              CGImageSourceGetStatus(source) == .statusComplete,
              CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete else { throw error }
        self.data = data
        self.image = image
    }
}

struct MapGeometry {
    let rect: CGRect

    init(image: CGSize, container: CGSize) {
        let scale = min(container.width / image.width, container.height / image.height)
        let size = CGSize(width: image.width * scale, height: image.height * scale)
        rect = CGRect(x: (container.width - size.width) / 2, y: (container.height - size.height) / 2,
                      width: size.width, height: size.height)
    }

    func marker(at point: CGPoint, mapID: String) -> MapMarker? {
        guard rect.width > 0, rect.height > 0,
              (rect.minX...rect.maxX).contains(point.x), (rect.minY...rect.maxY).contains(point.y) else { return nil }
        return MapMarker(mapId: mapID, x: (point.x - rect.minX) / rect.width, y: (point.y - rect.minY) / rect.height)
    }

    func position(_ marker: MapMarker) -> CGPoint {
        CGPoint(x: rect.minX + marker.x * rect.width, y: rect.minY + marker.y * rect.height)
    }
}
