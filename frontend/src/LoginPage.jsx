import { useState } from 'react'
import './login-style.css'

export default function LoginPage({ onLogin }) {
    const [role, setRole] = useState('student')
    const [userId, setUserId] = useState('')
    const [password, setPassword] = useState('')
    const [error, setError] = useState('')
    const [loading, setLoading] = useState(false)

    const handleSubmit = async (e) => {
        e.preventDefault()
        setError('')
        setLoading(true)

        // Validate inputs
        if (!userId.trim()) {
            setError('Please enter your ID')
            setLoading(false)
            return
        }
        if (!password.trim()) {
            setError('Please enter your password')
            setLoading(false)
            return
        }

        try {
            // Call authentication endpoint
            const res = await fetch('http://localhost:8000/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    role: role,
                    user_id: userId,
                    password: password
                })
            })

            const data = await res.json()

            if (!res.ok) {
                setError(data.detail || 'Login failed')
                setLoading(false)
                return
            }

            // Call parent onLogin with user info
            onLogin({
                role: data.role,
                studentId: data.student_id || '',
                advisorId: data.advisor_id || '',
                sessionId: data.session_id || '',
                name: data.name
            })
        } catch (error) {
            setError(`Connection error: ${error.message}`)
        } finally {
            setLoading(false)
        }
    }

    return (
        <div className="login-container">
            <div className="login-box">
                <div className="login-header">
                    <h1>🎓 University Portal</h1>
                    <p>MCP Agent AI System</p>
                </div>

                <form onSubmit={handleSubmit} className="login-form">
                    <div className="form-group">
                        <label htmlFor="role">I am a:</label>
                        <select
                            id="role"
                            value={role}
                            onChange={(e) => setRole(e.target.value)}
                            className="form-input"
                        >
                            <option value="student">Student</option>
                            <option value="advisor">Advisor</option>
                            <option value="admin">Administrator</option>
                        </select>
                    </div>

                    <div className="form-group">
                        <label htmlFor="userId">
                            {role === 'student' ? 'Student ID' : role === 'advisor' ? 'Advisor ID' : 'Admin ID'}:
                        </label>
                        <input
                            id="userId"
                            type="text"
                            value={userId}
                            onChange={(e) => setUserId(e.target.value)}
                            placeholder="Enter your ID"
                            className="form-input"
                            disabled={loading}
                        />
                    </div>

                    <div className="form-group">
                        <label htmlFor="password">Password:</label>
                        <input
                            id="password"
                            type="password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            placeholder="Enter your password"
                            className="form-input"
                            disabled={loading}
                        />
                    </div>

                    {error && <div className="error-message">{error}</div>}

                    <button
                        type="submit"
                        className="login-button"
                        disabled={loading}
                    >
                        {loading ? 'Logging in...' : 'Login'}
                    </button>
                </form>

                <div className="login-footer">
                    <p>Demo Credentials:</p>

                    <small>
                        Student:
                        Username = S001
                        Password = 1234567890123
                    </small>

                    <br />

                    <small>
                        Advisor:
                        Username = A001
                        Password = 0801111111
                    </small>

                    <br />

                    <small>
                        Admin:
                        Username = ADMIN
                        Password = admin123
                    </small>
                </div>
            </div>
        </div>
    )
}
