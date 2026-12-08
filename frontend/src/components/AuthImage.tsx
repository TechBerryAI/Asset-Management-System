import { useEffect, useState } from 'react';
import { fetchAuthorizedBlob } from '../api/client';

/** An image served by the API, which needs the sign-in token (a plain <img src> cannot send it). */
export default function AuthImage({
  fileId,
  thumb = false,
  alt,
  className,
  onClick,
}: {
  fileId: number;
  thumb?: boolean;
  alt: string;
  className?: string;
  onClick?: () => void;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    let objectUrl: string | null = null;
    setFailed(false);
    fetchAuthorizedBlob(`/api/files/${fileId}${thumb ? '?thumb=true' : ''}`)
      .then((blob) => {
        if (!alive) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [fileId, thumb]);

  if (failed) return <span className="auth-image-missing">Photo unavailable</span>;
  if (!url) return <span className="auth-image-loading" aria-label="Loading photo" />;
  const img = <img src={url} alt={alt} className={className} />;
  return onClick ? (
    <button type="button" className="auth-image-button" onClick={onClick} aria-label={`Open ${alt}`}>
      {img}
    </button>
  ) : (
    img
  );
}
