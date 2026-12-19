package com.ytdlp.webui;

import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMuxer;

import java.nio.ByteBuffer;

/**
 * Remuxes an MP4 video track and an M4A audio track into one MP4 using
 * platform APIs, so no ffmpeg binary is needed on Android.
 */
public final class MediaMerger {
    private static final int MIN_BUFFER_SIZE = 4 * 1024 * 1024;

    private MediaMerger() {
    }

    /**
     * @return null on success, otherwise an error message
     */
    public static String merge(String videoPath, String audioPath, String outputPath) {
        MediaExtractor videoExtractor = new MediaExtractor();
        MediaExtractor audioExtractor = new MediaExtractor();
        MediaMuxer muxer = null;
        try {
            videoExtractor.setDataSource(videoPath);
            audioExtractor.setDataSource(audioPath);

            int videoTrack = selectTrack(videoExtractor, "video/");
            int audioTrack = selectTrack(audioExtractor, "audio/");
            if (videoTrack < 0) {
                return "No video track found in " + videoPath;
            }
            if (audioTrack < 0) {
                return "No audio track found in " + audioPath;
            }

            MediaFormat videoFormat = videoExtractor.getTrackFormat(videoTrack);
            MediaFormat audioFormat = audioExtractor.getTrackFormat(audioTrack);

            muxer = new MediaMuxer(outputPath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            int muxVideo = muxer.addTrack(videoFormat);
            int muxAudio = muxer.addTrack(audioFormat);
            muxer.start();

            videoExtractor.selectTrack(videoTrack);
            writeTrack(videoExtractor, muxer, muxVideo, bufferSize(videoFormat));
            audioExtractor.selectTrack(audioTrack);
            writeTrack(audioExtractor, muxer, muxAudio, bufferSize(audioFormat));

            muxer.stop();
            return null;
        } catch (Exception error) {
            return error.getClass().getSimpleName() + ": " + error.getMessage();
        } finally {
            if (muxer != null) {
                try {
                    muxer.release();
                } catch (Exception ignored) {
                }
            }
            videoExtractor.release();
            audioExtractor.release();
        }
    }

    private static int selectTrack(MediaExtractor extractor, String mimePrefix) {
        for (int index = 0; index < extractor.getTrackCount(); index++) {
            MediaFormat format = extractor.getTrackFormat(index);
            String mime = format.getString(MediaFormat.KEY_MIME);
            if (mime != null && mime.startsWith(mimePrefix)) {
                return index;
            }
        }
        return -1;
    }

    private static int bufferSize(MediaFormat format) {
        int size = MIN_BUFFER_SIZE;
        if (format.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) {
            size = Math.max(size, format.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE));
        }
        return size;
    }

    private static void writeTrack(MediaExtractor extractor, MediaMuxer muxer, int track, int bufferSize) {
        ByteBuffer buffer = ByteBuffer.allocateDirect(bufferSize);
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (true) {
            int size = extractor.readSampleData(buffer, 0);
            if (size < 0) {
                break;
            }
            info.offset = 0;
            info.size = size;
            info.presentationTimeUs = extractor.getSampleTime();
            info.flags = extractor.getSampleFlags();
            muxer.writeSampleData(track, buffer, info);
            extractor.advance();
        }
    }
}
