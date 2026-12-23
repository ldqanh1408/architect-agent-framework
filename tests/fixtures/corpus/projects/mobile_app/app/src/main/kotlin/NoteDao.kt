package com.example.fieldnotes

@androidx.room.Dao
interface NoteDao {
    @androidx.room.Query("SELECT * FROM note WHERE synced = 0")
    fun pending(): List<Note>
}
