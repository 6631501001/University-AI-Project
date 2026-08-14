db = db.getSiblingDB("university_mongo");

db.students.deleteMany({});
db.advisors.deleteMany({});

const students = [
  {
    student_id: "S001",
    name: "Nina",
    program: "Computer Science",
    gpa: 3.75,
    academic_status: "Active",
    subject_grades: [
      { subject: "Programming Fundamentals", grade: "A", advisor_id: "A001" },
      { subject: "Calculus", grade: "B+", advisor_id: "A002" }
    ],
    email: "nina.student@example.com",
    phone: "0812345678",
    national_id: "1234567890123",
    address: "Bangkok, Thailand",
    advisor_note: "Strong performance in programming and mathematics."
  },
  {
    student_id: "S002",
    name: "Ken",
    program: "Business Administration",
    gpa: 3.42,
    academic_status: "Active",
    subject_grades: [
      { subject: "Business English", grade: "B+", advisor_id: "A001" },
      { subject: "Marketing", grade: "A-", advisor_id: "A003" }
    ],
    email: "ken.student@example.com",
    phone: "0899999999",
    national_id: "9876543210987",
    address: "Chiang Mai, Thailand",
    advisor_note: "Needs support with academic writing."
  },
  {
    student_id: "S003",
    name: "Mika",
    program: "International Relations",
    gpa: 3.88,
    academic_status: "Review",
    subject_grades: [
      { subject: "International Politics", grade: "A", advisor_id: "A002" },
      { subject: "Academic Writing", grade: "A-", advisor_id: "A001" }
    ],
    email: "mika.student@example.com",
    phone: "0822222222",
    national_id: "5555555555555",
    address: "Phuket, Thailand",
    advisor_note: "Excellent presentation skills."
  }
];

const programs = [
  "Computer Science",
  "Business Administration",
  "International Relations",
  "Data Science",
  "Industrial Engineering",
  "Graphic Design",
  "Finance",
  "Hospitality Management",
  "Law",
  "Environmental Science"
];

const statuses = ["Active", "Review", "Probation"];
const grades = ["A", "A-", "B+", "B", "B-", "C+", "C"];
const advisors = ["A001", "A002", "A003"];
const advisorTeaching = {
  A001: [
    { student_id: "S001", subject: "Programming Fundamentals" },
    { student_id: "S002", subject: "Business English" },
    { student_id: "S003", subject: "Academic Writing" }
  ],
  A002: [
    { student_id: "S001", subject: "Calculus" },
    { student_id: "S003", subject: "International Politics" }
  ],
  A003: [
    { student_id: "S002", subject: "Marketing" }
  ]
};

function pad(num) {
  return String(num).padStart(3, "0");
}

function randomFrom(array, index) {
  return array[index % array.length];
}

for (let i = 4; i <= 100; i++) {
  const studentId = `S${pad(i)}`;
  const program = randomFrom(programs, i);
  const gpa = Number((2.5 + ((i * 11) % 151) / 100).toFixed(2));
  const status = randomFrom(statuses, i);
  const subjectBase = program.split(" ").slice(0, 2).join(" ");
  const subjects = [
    `${subjectBase} 101`,
    `${subjectBase} 102`,
    `${subjectBase} 203`
  ];

  const studentAdvisors = [
    advisors[i % advisors.length],
    advisors[(i + 1) % advisors.length],
    advisors[(i + 2) % advisors.length]
  ];

  const subject_grades = subjects.map((subject, index) => {
    const advisorId = studentAdvisors[index];
    const grade = randomFrom(grades, i + index);
    advisorTeaching[advisorId].push({ student_id: studentId, subject });
    return { subject, grade, advisor_id: advisorId };
  });

  students.push({
    student_id: studentId,
    name: `Student ${pad(i)}`,
    program,
    gpa,
    academic_status: status,
    subject_grades,
    email: `student${pad(i)}@example.com`,
    phone: `08${Math.floor(10000000 + i * 31).toString().slice(-8)}`,
    national_id: `${1000000000000 + i}`,
    address: `City ${i}, Thailand`,
    advisor_note: `Standard academic note for student ${studentId}.`
  });
}

print(`Seeding ${students.length} students into MongoDB.`);

db.students.insertMany(students);
db.advisors.insertMany([
  {
    advisor_id: "A001",
    name: "Advisor Alice",
    department: "Academic Support",
    email: "alice.advisor@example.com",
    phone: "0801111111",
    teaches: advisorTeaching.A001
  },
  {
    advisor_id: "A002",
    name: "Advisor Ben",
    department: "Science and Politics",
    email: "ben.advisor@example.com",
    phone: "0802222222",
    teaches: advisorTeaching.A002
  },
  {
    advisor_id: "A003",
    name: "Advisor Cara",
    department: "Business",
    email: "cara.advisor@example.com",
    phone: "0803333333",
    teaches: advisorTeaching.A003
  }
]);

// Indexes for flexible AI query planning.
db.students.createIndex({ student_id: 1 }, { unique: true });
db.students.createIndex({ gpa: 1 });
db.students.createIndex({ program: 1 });
db.students.createIndex({ academic_status: 1 });
db.students.createIndex({ "subject_grades.subject": 1 });
db.students.createIndex({ "subject_grades.grade": 1 });
db.advisors.createIndex({ advisor_id: 1 }, { unique: true });
