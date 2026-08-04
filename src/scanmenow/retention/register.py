"""
Deprecated. The retention clock no longer lives in a database.

It is now stamped onto each file's own metadata (embedded document property or
NTFS Alternate Data Stream) so it persists independently of ScanMeNow. See
scanmenow.retention.stamp (read_stamp / stamp_file).
"""
