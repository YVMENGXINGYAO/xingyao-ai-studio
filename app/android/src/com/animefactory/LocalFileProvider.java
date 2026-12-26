package com.animefactory;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;

import java.io.File;
import java.io.FileNotFoundException;

/** Read-only content provider for files stored inside the app's private local data dir. */
public class LocalFileProvider extends ContentProvider {
    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        String name = uri.getLastPathSegment();
        if (name == null || !name.matches("[A-Za-z0-9._\\-]+")) {
            throw new FileNotFoundException("invalid name");
        }
        try {
            File dir = new File(getContext().getFilesDir(), "local/files");
            File f = new File(dir, name);
            if (!f.isFile() || !f.getCanonicalFile().getParentFile().equals(dir.getCanonicalFile())) {
                throw new FileNotFoundException("missing file");
            }
            return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
        } catch (Exception e) {
            throw new FileNotFoundException("cannot open");
        }
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] args, String sort) {
        return null;
    }

    @Override
    public String getType(Uri uri) {
        String name = uri.getLastPathSegment();
        if (name != null && name.endsWith(".zip")) return "application/zip";
        if (name != null && name.endsWith(".mp4")) return "video/mp4";
        if (name != null && name.endsWith(".webm")) return "video/webm";
        if (name != null && (name.endsWith(".jpg") || name.endsWith(".jpeg"))) return "image/jpeg";
        if (name != null && name.endsWith(".png")) return "image/png";
        return "application/octet-stream";
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] args) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] args) {
        return 0;
    }
}
