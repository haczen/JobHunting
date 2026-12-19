package com.lulu.agent.data.local.dao

import androidx.room.Dao
import androidx.room.Delete
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import androidx.room.Update
import com.lulu.agent.data.local.entity.KnowledgeEntity
import kotlinx.coroutines.flow.Flow

@Dao
interface KnowledgeDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(entity: KnowledgeEntity): Long

    @Update
    suspend fun update(entity: KnowledgeEntity)

    @Delete
    suspend fun delete(entity: KnowledgeEntity)

    @Query("DELETE FROM knowledge WHERE id = :id")
    suspend fun deleteById(id: Long)

    @Query("SELECT * FROM knowledge WHERE enabled = 1 ORDER BY weight DESC, updated_at DESC")
    suspend fun listEnabled(): List<KnowledgeEntity>

    @Query("SELECT * FROM knowledge ORDER BY weight DESC, updated_at DESC")
    suspend fun listAll(): List<KnowledgeEntity>

    @Query("SELECT * FROM knowledge ORDER BY weight DESC, updated_at DESC")
    fun observeAll(): Flow<List<KnowledgeEntity>>

    @Query("SELECT * FROM knowledge WHERE id = :id LIMIT 1")
    suspend fun findById(id: Long): KnowledgeEntity?

    @Query("SELECT * FROM knowledge WHERE title = :title LIMIT 1")
    suspend fun findByTitle(title: String): KnowledgeEntity?

    @Query("SELECT COUNT(*) FROM knowledge")
    suspend fun count(): Int
}
