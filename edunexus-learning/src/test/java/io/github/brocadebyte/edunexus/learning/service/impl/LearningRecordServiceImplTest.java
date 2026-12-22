package io.github.brocadebyte.edunexus.learning.service.impl;

import io.github.brocadebyte.edunexus.api.client.course.CourseClient;
import io.github.brocadebyte.edunexus.common.exceptions.BadRequestException;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.learning.service.ILearningLessonService;
import io.github.brocadebyte.edunexus.learning.utils.LearningRecordDelayTaskHandler;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class LearningRecordServiceImplTest {

    @AfterEach
    void clearUserContext() {
        UserContext.removeUser();
    }

    @Test
    void shouldReturnBusinessErrorWhenUserHasNotEnrolledCourse() {
        ILearningLessonService lessonService = mock(ILearningLessonService.class);
        LearningRecordServiceImpl service = new LearningRecordServiceImpl(
                lessonService,
                mock(CourseClient.class),
                mock(LearningRecordDelayTaskHandler.class)
        );
        UserContext.setUser(2L);
        when(lessonService.queryByUserAndCourseId(2L, 1468L)).thenReturn(null);

        BadRequestException exception = assertThrows(
                BadRequestException.class,
                () -> service.queryLearningRecordByCourse(1468L)
        );

        assertEquals(400, exception.getStatus());
        assertEquals("您尚未报名该课程，暂无学习进度", exception.getMessage());
        verify(lessonService).queryByUserAndCourseId(2L, 1468L);
    }
}