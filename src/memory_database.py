"""
Memory Database Module
SQLite-based persistent storage for emotion tracking sessions and memories
"""

import sqlite3
import json
import logging
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from config import BASE_DIR, LOGGING_CONFIG

# Setup logging
logging.basicConfig(
    filename=LOGGING_CONFIG['log_file'],
    level=LOGGING_CONFIG['log_level'],
    format=LOGGING_CONFIG['log_format']
)
logger = logging.getLogger(__name__)


class MemoryDatabase:
    """SQLite-based memory storage for emotion tracking sessions"""
    
    def __init__(self, db_path: Optional[Path] = None):
        """Initialize the memory database
        
        Args:
            db_path: Optional custom path for database file
        """
        if db_path is None:
            db_path = BASE_DIR / "data" / "memory.db"
        
        # Create data directory if needed
        db_path.parent.mkdir(parents=True, exist_ok=True)
        
        self.db_path = db_path
        self.conn = None
        self._init_database()
        logger.info(f"Memory database initialized at {self.db_path}")
    
    def _get_connection(self) -> sqlite3.Connection:
        """Get database connection with row factory"""
        if self.conn is None:
            self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
        return self.conn
    
    def _init_database(self):
        """Initialize database with schema"""
        conn = self._get_connection()
        cursor = conn.cursor()
        
        # Sessions table - tracks each tracking session
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                start_time TIMESTAMP NOT NULL,
                end_time TIMESTAMP,
                duration_minutes REAL,
                mood_score REAL,
                chat_summary TEXT,
                topics TEXT,
                dominant_emotion TEXT,
                dominant_score REAL,
                message_count INTEGER DEFAULT 0
            )
        ''')
        
        # Emotion snapshots - time-series emotion data linked to chat messages
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS emotion_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                timestamp TIMESTAMP NOT NULL,
                emotion_data TEXT NOT NULL,
                message_context TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            )
        ''')
        
        # Conversation memories - important details to remember
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS conversation_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP NOT NULL,
                type TEXT NOT NULL,
                content TEXT NOT NULL,
                importance REAL DEFAULT 0.5,
                emotions TEXT,
                session_id TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            )
        ''')
        
        # Weekly health scores - aggregated emotional health metrics
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS weekly_health_scores (
                week TEXT PRIMARY KEY,
                score REAL NOT NULL,
                avg_positive REAL,
                avg_negative REAL,
                sample_count INTEGER,
                calculated_at TIMESTAMP
            )
        ''')
        
        # AI-generated insights - patterns and recommendations
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS insights (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                generated_date TIMESTAMP NOT NULL,
                text TEXT NOT NULL,
                confidence REAL DEFAULT 0.5,
                based_on TEXT,
                category TEXT DEFAULT 'pattern',
                is_active INTEGER DEFAULT 1
            )
        ''')
        
        # Create indexes for common queries
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_snapshots_session 
            ON emotion_snapshots(session_id)
        ''')
        
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_snapshots_time 
            ON emotion_snapshots(timestamp)
        ''')
        
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_memories_session 
            ON conversation_memories(session_id)
        ''')
        
        cursor.execute('''
            CREATE INDEX IF NOT EXISTS idx_memories_type 
            ON conversation_memories(type)
        ''')
        
        conn.commit()
    
    # =========================================================================
    # Session Management
    # =========================================================================
    
    def create_session(self, session_id: Optional[str] = None) -> str:
        """Create a new tracking session
        
        Args:
            session_id: Optional custom session ID, generates UUID if not provided
            
        Returns:
            The session ID
        """
        if session_id is None:
            session_id = str(uuid.uuid4())
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO sessions (session_id, start_time)
                VALUES (?, ?)
            ''', (session_id, datetime.now().isoformat()))
            conn.commit()
            logger.info(f"Created new session: {session_id}")
            return session_id
        except Exception as e:
            logger.error(f"Error creating session: {e}")
            raise
    
    def end_session(self, session_id: str, summary: str = None, 
                    topics: List[str] = None) -> bool:
        """End a tracking session and calculate statistics
        
        Args:
            session_id: The session to end
            summary: Optional chat summary
            topics: Optional list of topics discussed
            
        Returns:
            True if successful
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            # Get session start time
            cursor.execute('''
                SELECT start_time FROM sessions WHERE session_id = ?
            ''', (session_id,))
            row = cursor.fetchone()
            
            if not row:
                logger.warning(f"Session not found: {session_id}")
                return False
            
            start_time = datetime.fromisoformat(row['start_time'])
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds() / 60
            
            # Calculate dominant emotion from snapshots
            cursor.execute('''
                SELECT emotion_data FROM emotion_snapshots 
                WHERE session_id = ?
            ''', (session_id,))
            
            snapshots = cursor.fetchall()
            dominant_emotion = "neutral"
            dominant_score = 0.0
            mood_score = 5.0  # Default neutral
            
            if snapshots:
                # Aggregate emotions across all snapshots
                emotion_sums = {}
                emotion_counts = {}
                
                positive_emotions = ['happy', 'calm', 'confident', 'relaxed', 
                                   'trust', 'enthusiastic', 'interested', 'engaged']
                negative_emotions = ['sad', 'angry', 'anxious', 'stressed', 
                                   'frustrated', 'fear', 'distracted']
                
                total_positive = 0.0
                total_negative = 0.0
                
                for snapshot in snapshots:
                    emotions = json.loads(snapshot['emotion_data'])
                    for emotion, score in emotions.items():
                        emotion_sums[emotion] = emotion_sums.get(emotion, 0) + score
                        emotion_counts[emotion] = emotion_counts.get(emotion, 0) + 1
                        
                        if emotion in positive_emotions:
                            total_positive += score
                        elif emotion in negative_emotions:
                            total_negative += score
                
                # Find dominant emotion
                if emotion_counts:
                    emotion_avgs = {e: emotion_sums[e] / emotion_counts[e] 
                                  for e in emotion_sums}
                    dominant_emotion = max(emotion_avgs.items(), key=lambda x: x[1])[0]
                    dominant_score = emotion_avgs[dominant_emotion]
                
                # Calculate mood score (0-10 scale)
                count = len(snapshots)
                avg_positive = total_positive / count if count > 0 else 0
                avg_negative = total_negative / count if count > 0 else 0
                mood_score = (avg_positive - avg_negative) * 5 + 5
                mood_score = max(0, min(10, mood_score))
            
            # Update session
            cursor.execute('''
                UPDATE sessions SET
                    end_time = ?,
                    duration_minutes = ?,
                    mood_score = ?,
                    chat_summary = ?,
                    topics = ?,
                    dominant_emotion = ?,
                    dominant_score = ?,
                    message_count = ?
                WHERE session_id = ?
            ''', (end_time.isoformat(), duration, mood_score, summary,
                  json.dumps(topics) if topics else None,
                  dominant_emotion, dominant_score, len(snapshots), session_id))
            
            conn.commit()
            logger.info(f"Ended session {session_id}: duration={duration:.1f}min, mood={mood_score:.1f}")
            return True
            
        except Exception as e:
            logger.error(f"Error ending session: {e}")
            return False
    
    def get_sessions(self, limit: int = 20) -> List[Dict]:
        """Get recent completed sessions
        
        Args:
            limit: Maximum number of sessions to return
            
        Returns:
            List of session dictionaries
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM sessions 
                WHERE end_time IS NOT NULL
                ORDER BY start_time DESC 
                LIMIT ?
            ''', (limit,))
            
            sessions = []
            for row in cursor.fetchall():
                session = dict(row)
                if session['topics']:
                    session['topics'] = json.loads(session['topics'])
                sessions.append(session)
            
            return sessions
        except Exception as e:
            logger.error(f"Error getting sessions: {e}")
            return []
    
    def get_active_session(self) -> Optional[Dict]:
        """Get the currently active session (no end_time)
        
        Returns:
            Session dict or None
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM sessions 
                WHERE end_time IS NULL
                ORDER BY start_time DESC 
                LIMIT 1
            ''')
            row = cursor.fetchone()
            return dict(row) if row else None
        except Exception as e:
            logger.error(f"Error getting active session: {e}")
            return None
    
    # =========================================================================
    # Emotion Snapshots
    # =========================================================================
    
    def add_emotion_snapshot(self, session_id: str, emotions: Dict[str, float],
                            message_context: str = None) -> bool:
        """Store an emotion snapshot linked to a chat message
        
        Args:
            session_id: The session this snapshot belongs to
            emotions: Dictionary of emotion scores (0.0-1.0)
            message_context: Optional context about the message
            
        Returns:
            True if successful
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO emotion_snapshots (session_id, timestamp, emotion_data, message_context)
                VALUES (?, ?, ?, ?)
            ''', (session_id, datetime.now().isoformat(), json.dumps(emotions), message_context))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error adding emotion snapshot: {e}")
            return False
    
    def get_emotion_timeline(self, days: int = 7) -> List[Dict]:
        """Get emotion data for timeline graph
        
        Args:
            days: Number of days to look back
            
        Returns:
            List of timestamp/emotion pairs
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            cutoff = (datetime.now() - timedelta(days=days)).isoformat()
            
            cursor.execute('''
                SELECT timestamp, emotion_data, message_context
                FROM emotion_snapshots
                WHERE timestamp >= ?
                ORDER BY timestamp ASC
            ''', (cutoff,))
            
            timeline = []
            for row in cursor.fetchall():
                timeline.append({
                    'timestamp': row['timestamp'],
                    'emotions': json.loads(row['emotion_data']),
                    'context': row['message_context']
                })
            
            return timeline
        except Exception as e:
            logger.error(f"Error getting emotion timeline: {e}")
            return []
    
    # =========================================================================
    # Conversation Memories
    # =========================================================================
    
    def add_memory(self, content: str, memory_type: str,
                   importance: float = 0.5, emotions: Dict = None,
                   session_id: str = None) -> bool:
        """Add a conversation memory
        
        Args:
            content: The memory content
            memory_type: Type of memory (preference, topic, moment, etc.)
            importance: Importance score 0.0-1.0
            emotions: Optional emotions at time of memory
            session_id: Optional session this memory belongs to
            
        Returns:
            True if successful
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO conversation_memories 
                (timestamp, type, content, importance, emotions, session_id)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (datetime.now().isoformat(), memory_type, content, importance,
                  json.dumps(emotions) if emotions else None, session_id))
            conn.commit()
            logger.info(f"Added memory: {memory_type} - {content[:50]}...")
            return True
        except Exception as e:
            logger.error(f"Error adding memory: {e}")
            return False
    
    def get_memories(self, limit: int = 10, memory_type: str = None) -> List[Dict]:
        """Get conversation memories
        
        Args:
            limit: Maximum number to return
            memory_type: Optional filter by type
            
        Returns:
            List of memory dictionaries
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            if memory_type:
                cursor.execute('''
                    SELECT * FROM conversation_memories 
                    WHERE type = ?
                    ORDER BY importance DESC, timestamp DESC 
                    LIMIT ?
                ''', (memory_type, limit))
            else:
                cursor.execute('''
                    SELECT * FROM conversation_memories 
                    ORDER BY importance DESC, timestamp DESC 
                    LIMIT ?
                ''', (limit,))
            
            memories = []
            for row in cursor.fetchall():
                memory = dict(row)
                if memory['emotions']:
                    memory['emotions'] = json.loads(memory['emotions'])
                memories.append(memory)
            
            return memories
        except Exception as e:
            logger.error(f"Error getting memories: {e}")
            return []
    
    # =========================================================================
    # Weekly Health Scores
    # =========================================================================
    
    def calculate_weekly_health_score(self, week: str = None) -> Optional[Dict]:
        """Calculate emotional health score for a week
        
        Args:
            week: Week in format YYYY-WNN, defaults to current week
            
        Returns:
            Health score dictionary or None
        """
        if week is None:
            week = datetime.now().strftime("%Y-W%W")
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            # Get all snapshots for this week
            cursor.execute('''
                SELECT emotion_data FROM emotion_snapshots
                WHERE strftime('%Y-W%W', timestamp) = ?
            ''', (week,))
            
            rows = cursor.fetchall()
            if not rows:
                return None
            
            positive_emotions = ['happy', 'calm', 'confident', 'relaxed', 
                               'trust', 'enthusiastic', 'interested', 'engaged']
            negative_emotions = ['sad', 'angry', 'anxious', 'stressed', 
                               'frustrated', 'fear', 'distracted']
            
            total_positive = 0.0
            total_negative = 0.0
            
            for row in rows:
                emotions = json.loads(row['emotion_data'])
                for emotion, score in emotions.items():
                    if emotion in positive_emotions:
                        total_positive += score
                    elif emotion in negative_emotions:
                        total_negative += score
            
            count = len(rows)
            avg_positive = total_positive / count
            avg_negative = total_negative / count
            
            # Calculate score (0-10 scale)
            score = (avg_positive - avg_negative) * 5 + 5
            score = max(0, min(10, score))
            
            # Store in database
            cursor.execute('''
                INSERT OR REPLACE INTO weekly_health_scores 
                (week, score, avg_positive, avg_negative, sample_count, calculated_at)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (week, score, avg_positive, avg_negative, count, datetime.now().isoformat()))
            conn.commit()
            
            return {
                'week': week,
                'score': round(score, 1),
                'avg_positive': round(avg_positive, 3),
                'avg_negative': round(avg_negative, 3),
                'sample_count': count
            }
        except Exception as e:
            logger.error(f"Error calculating weekly health score: {e}")
            return None
    
    def get_weekly_health_scores(self, weeks: int = 4) -> List[Dict]:
        """Get recent weekly health scores
        
        Args:
            weeks: Number of weeks to return
            
        Returns:
            List of weekly score dictionaries
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM weekly_health_scores 
                ORDER BY week DESC 
                LIMIT ?
            ''', (weeks,))
            
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"Error getting weekly scores: {e}")
            return []
    
    # =========================================================================
    # Insights Generation
    # =========================================================================
    
    def generate_insights(self) -> List[Dict]:
        """Generate insights based on pattern detection
        
        Returns:
            List of newly generated insights
        """
        insights = []
        
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            # Clear old insights before generating new ones
            cursor.execute('DELETE FROM insights')
            
            # Insight 1: Most common emotion overall
            cursor.execute('SELECT emotion_data FROM emotion_snapshots')
            all_snapshots = cursor.fetchall()
            
            if all_snapshots:
                emotion_totals = {}
                for row in all_snapshots:
                    emotions = json.loads(row['emotion_data'])
                    for emotion, score in emotions.items():
                        emotion_totals[emotion] = emotion_totals.get(emotion, 0) + score
                
                if emotion_totals:
                    most_common = max(emotion_totals.items(), key=lambda x: x[1])
                    avg_score = most_common[1] / len(all_snapshots)
                    insights.append({
                        'text': f"Your most frequently expressed emotion is '{most_common[0]}' with an average intensity of {avg_score:.0%}",
                        'confidence': 0.85,
                        'based_on': f'{len(all_snapshots)} emotion samples',
                        'category': 'pattern'
                    })
            
            # Insight 2: Emotional stability
            if len(all_snapshots) >= 5:
                # Calculate variance of dominant emotions
                dominant_scores = []
                for row in all_snapshots:
                    emotions = json.loads(row['emotion_data'])
                    if emotions:
                        max_score = max(emotions.values())
                        dominant_scores.append(max_score)
                
                if dominant_scores:
                    mean = sum(dominant_scores) / len(dominant_scores)
                    variance = sum((s - mean) ** 2 for s in dominant_scores) / len(dominant_scores)
                    std_dev = variance ** 0.5
                    
                    if std_dev < 0.1:
                        stability = "very stable"
                    elif std_dev < 0.2:
                        stability = "stable"
                    elif std_dev < 0.3:
                        stability = "moderately variable"
                    else:
                        stability = "highly variable"
                    
                    insights.append({
                        'text': f"Your emotional state has been {stability} across sessions",
                        'confidence': 0.75,
                        'based_on': f'Analyzed {len(dominant_scores)} data points',
                        'category': 'pattern'
                    })
            
            # Insight 3: Session patterns
            cursor.execute('''
                SELECT duration_minutes, mood_score, dominant_emotion 
                FROM sessions WHERE end_time IS NOT NULL
                ORDER BY start_time DESC LIMIT 10
            ''')
            recent_sessions = cursor.fetchall()
            
            if len(recent_sessions) >= 3:
                avg_duration = sum(s['duration_minutes'] or 0 for s in recent_sessions) / len(recent_sessions)
                avg_mood = sum(s['mood_score'] or 5 for s in recent_sessions) / len(recent_sessions)
                
                mood_desc = "positive" if avg_mood > 6 else "neutral" if avg_mood > 4 else "negative"
                insights.append({
                    'text': f"Your average session lasts {avg_duration:.0f} minutes with a {mood_desc} mood score of {avg_mood:.1f}/10",
                    'confidence': 0.80,
                    'based_on': f'{len(recent_sessions)} recent sessions',
                    'category': 'pattern'
                })
            
            # Insight 4: Time-of-day patterns
            cursor.execute('''
                SELECT timestamp, emotion_data FROM emotion_snapshots
            ''')
            all_data = cursor.fetchall()
            
            if all_data:
                morning_emotions = []  # 6-12
                afternoon_emotions = []  # 12-18
                evening_emotions = []  # 18-24
                
                for row in all_data:
                    try:
                        timestamp = datetime.fromisoformat(row['timestamp'])
                        hour = timestamp.hour
                        emotions = json.loads(row['emotion_data'])
                        
                        if 6 <= hour < 12:
                            morning_emotions.append(emotions)
                        elif 12 <= hour < 18:
                            afternoon_emotions.append(emotions)
                        elif 18 <= hour <= 23:
                            evening_emotions.append(emotions)
                    except:
                        pass
                
                # Find which time has highest engagement
                def avg_engagement(emotion_list):
                    if not emotion_list:
                        return 0
                    return sum(e.get('engaged', 0) for e in emotion_list) / len(emotion_list)
                
                times = [
                    ('morning', avg_engagement(morning_emotions), len(morning_emotions)),
                    ('afternoon', avg_engagement(afternoon_emotions), len(afternoon_emotions)),
                    ('evening', avg_engagement(evening_emotions), len(evening_emotions))
                ]
                
                best_time = max(times, key=lambda x: x[1])
                if best_time[2] >= 3:  # At least 3 samples
                    insights.append({
                        'text': f"You tend to be most engaged during the {best_time[0]}",
                        'confidence': 0.70,
                        'based_on': f'{best_time[2]} samples from {best_time[0]} sessions',
                        'category': 'recommendation'
                    })
            
            # Insight 5: Stress/anxiety check
            high_stress_count = 0
            for row in all_snapshots:
                emotions = json.loads(row['emotion_data'])
                if emotions.get('stressed', 0) > 0.5 or emotions.get('anxious', 0) > 0.5:
                    high_stress_count += 1
            
            if all_snapshots:
                stress_percentage = (high_stress_count / len(all_snapshots)) * 100
                if stress_percentage > 30:
                    insights.append({
                        'text': f"Elevated stress or anxiety detected in {stress_percentage:.0f}% of your interactions. Consider taking breaks.",
                        'confidence': 0.85,
                        'based_on': f'{high_stress_count} high-stress moments detected',
                        'category': 'recommendation'
                    })
                elif stress_percentage < 10 and len(all_snapshots) >= 10:
                    insights.append({
                        'text': "Great news! Your stress levels have been consistently low",
                        'confidence': 0.80,
                        'based_on': f'Only {stress_percentage:.0f}% high-stress moments',
                        'category': 'positive'
                    })
            
            # Save all insights to database
            for insight in insights:
                cursor.execute('''
                    INSERT INTO insights (generated_date, text, confidence, based_on, category)
                    VALUES (?, ?, ?, ?, ?)
                ''', (datetime.now().isoformat(), insight['text'], insight['confidence'],
                      insight['based_on'], insight['category']))
            
            conn.commit()
            logger.info(f"Generated {len(insights)} insights")
            return insights
            
        except Exception as e:
            logger.error(f"Error generating insights: {e}")
            return []
    
    def get_insights(self, limit: int = 10) -> List[Dict]:
        """Get recent insights
        
        Args:
            limit: Maximum number to return
            
        Returns:
            List of insight dictionaries
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT * FROM insights 
                WHERE is_active = 1
                ORDER BY generated_date DESC 
                LIMIT ?
            ''', (limit,))
            
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"Error getting insights: {e}")
            return []
    
    # =========================================================================
    # Statistics
    # =========================================================================
    
    def get_statistics(self) -> Dict:
        """Get overall statistics
        
        Returns:
            Dictionary with various statistics
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            stats = {}
            
            # Total completed sessions
            cursor.execute('SELECT COUNT(*) as count FROM sessions WHERE end_time IS NOT NULL')
            stats['total_sessions'] = cursor.fetchone()['count']
            
            # Total emotion snapshots (messages)
            cursor.execute('SELECT COUNT(*) as count FROM emotion_snapshots')
            stats['total_snapshots'] = cursor.fetchone()['count']
            
            # Total memories
            cursor.execute('SELECT COUNT(*) as count FROM conversation_memories')
            stats['total_memories'] = cursor.fetchone()['count']
            
            # Average session duration
            cursor.execute('SELECT AVG(duration_minutes) as avg FROM sessions WHERE duration_minutes IS NOT NULL')
            result = cursor.fetchone()['avg']
            stats['avg_session_minutes'] = round(result, 1) if result else 0
            
            # Average mood score
            cursor.execute('SELECT AVG(mood_score) as avg FROM sessions WHERE mood_score IS NOT NULL')
            result = cursor.fetchone()['avg']
            stats['avg_mood_score'] = round(result, 1) if result else 5.0
            
            # Most common emotion
            cursor.execute('SELECT emotion_data FROM emotion_snapshots')
            
            emotion_sums = {}
            emotion_counts = {}
            
            for row in cursor.fetchall():
                emotions = json.loads(row['emotion_data'])
                for emotion, score in emotions.items():
                    emotion_sums[emotion] = emotion_sums.get(emotion, 0) + score
                    emotion_counts[emotion] = emotion_counts.get(emotion, 0) + 1
            
            if emotion_counts:
                emotion_avgs = {e: emotion_sums[e] / emotion_counts[e] 
                              for e in emotion_sums}
                most_common = max(emotion_avgs.items(), key=lambda x: x[1])
                stats['most_common_emotion'] = most_common[0]
                stats['most_common_emotion_avg'] = round(most_common[1], 3)
            else:
                stats['most_common_emotion'] = 'neutral'
                stats['most_common_emotion_avg'] = 0.0
            
            # First and last activity dates
            cursor.execute('SELECT MIN(start_time) as first FROM sessions')
            result = cursor.fetchone()['first']
            stats['first_session'] = result
            
            cursor.execute('SELECT MAX(start_time) as last FROM sessions')
            result = cursor.fetchone()['last']
            stats['last_session'] = result
            
            return stats
            
        except Exception as e:
            logger.error(f"Error getting statistics: {e}")
            return {
                'total_sessions': 0,
                'total_snapshots': 0,
                'total_memories': 0,
                'avg_session_minutes': 0,
                'avg_mood_score': 5.0,
                'most_common_emotion': 'neutral',
                'most_common_emotion_avg': 0.0
            }
    
    # =========================================================================
    # Data Management
    # =========================================================================
    
    def clear_all_data(self) -> bool:
        """Clear all memory data (for privacy)
        
        Returns:
            True if successful
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute('DELETE FROM emotion_snapshots')
            cursor.execute('DELETE FROM conversation_memories')
            cursor.execute('DELETE FROM sessions')
            cursor.execute('DELETE FROM weekly_health_scores')
            cursor.execute('DELETE FROM insights')
            conn.commit()
            logger.info("All memory data cleared")
            return True
        except Exception as e:
            logger.error(f"Error clearing data: {e}")
            return False
    
    def export_to_json(self) -> Dict:
        """Export all data as JSON-serializable dictionary
        
        Returns:
            Dictionary with all data
        """
        try:
            data = {
                'sessions': self.get_sessions(limit=1000),
                'emotion_timeline': self.get_emotion_timeline(days=365),
                'memories': self.get_memories(limit=1000),
                'weekly_scores': self.get_weekly_health_scores(weeks=52),
                'insights': self.get_insights(limit=100),
                'statistics': self.get_statistics(),
                'exported_at': datetime.now().isoformat()
            }
            return data
        except Exception as e:
            logger.error(f"Error exporting data: {e}")
            return {'error': str(e)}
    
    def close(self):
        """Close database connection"""
        if self.conn:
            self.conn.close()
            self.conn = None
            logger.info("Memory database connection closed")

