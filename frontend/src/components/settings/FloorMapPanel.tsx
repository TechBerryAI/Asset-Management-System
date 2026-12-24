import PdfSettingsPanel from './PdfSettingsPanel';

/** Settings → Maps: office floor map and server room PDFs, view or download. */
export default function FloorMapPanel() {
  return (
    <div className="user-manual">
      <PdfSettingsPanel
        config={{
          apiPath: '/api/floor-map',
          title: 'Floor map',
          intro: 'See the office floor map. You can view the PDF here or download it.',
          emptyAdmin: 'No floor map is uploaded yet. Upload a PDF so users can see the office layout.',
          emptyUser: 'No floor map is uploaded yet. Ask an Admin to add it in Settings.',
          uploadTitle: 'Upload floor map',
          uploadHint: 'Choose a PDF. The new file replaces the current floor map. Users can then view it here or download it.',
          uploadedNotice: 'Floor map uploaded. Users can now view or download it.',
          downloadFallback: 'floor-map.pdf',
          frameTitle: 'Floor map PDF',
          inputName: 'floor_map',
        }}
      />
      <PdfSettingsPanel
        config={{
          apiPath: '/api/floor-map/server-room',
          title: 'Server room',
          intro: 'See the server room layout. You can view the PDF here or download it.',
          emptyAdmin: 'No server room PDF is uploaded yet. Upload a PDF so users can see the server room.',
          emptyUser: 'No server room PDF is uploaded yet. Ask an Admin to add it in Settings.',
          uploadTitle: 'Upload server room PDF',
          uploadHint:
            'Choose a PDF. The new file replaces the current server room PDF. Users can then view it here or download it.',
          uploadedNotice: 'Server room PDF uploaded. Users can now view or download it.',
          downloadFallback: 'server-room.pdf',
          frameTitle: 'Server room PDF',
          inputName: 'server_room',
        }}
      />
    </div>
  );
}
