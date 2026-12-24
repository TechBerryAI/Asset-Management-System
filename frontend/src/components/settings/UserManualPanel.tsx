import PdfSettingsPanel from './PdfSettingsPanel';

/** Settings → User manual: read the PDF on this page, or download it. Admins can upload a new file. */
export default function UserManualPanel() {
  return (
    <PdfSettingsPanel
      config={{
        apiPath: '/api/user-manual',
        title: 'User manual',
        intro: 'Read how to use this app. You can view the PDF here or download it.',
        emptyAdmin: 'No user manual is uploaded yet. Upload a PDF so users can learn how to use the app.',
        emptyUser: 'No user manual is uploaded yet. Ask an Admin to add it in Settings.',
        uploadTitle: 'Upload user manual',
        uploadHint: 'Choose a PDF. The new file replaces the current manual. Users can then view it here or download it.',
        uploadedNotice: 'User manual uploaded. Users can now view or download it.',
        downloadFallback: 'user-manual.pdf',
        frameTitle: 'User manual PDF',
        inputName: 'manual',
      }}
    />
  );
}
